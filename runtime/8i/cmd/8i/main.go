package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	eighti "github.com/8iops/agent-gitops/runtime/8i"
	"github.com/8iops/agent-gitops/runtime/8i/catalogadapter"
	"github.com/8iops/agent-gitops/runtime/8i/internal/custody"
	"log"
	"net/http"
	"os"
	"strings"
	"time"
)

func main() {
	if len(os.Args) == 2 && os.Args[1] == "describe-self" {
		if e := describeSelf(); e != nil {
			log.Fatal(e)
		}
		return
	}
	if len(os.Args) == 2 && os.Args[1] == "register-service" {
		receipt, err := registerService()
		if err != nil {
			log.Fatal(err)
		}
		fmt.Println(receipt)
		return
	}
	if len(os.Args) > 1 {
		if os.Args[1] != "prepare-custody" {
			log.Fatal("unsupported command")
		}
		flags := flag.NewFlagSet("prepare-custody", flag.ExitOnError)
		source := flags.String("source", "", "customer Secret projection")
		destination := flags.String("destination", "", "private emptyDir")
		files := flags.String("files", "", "exact comma-separated Secret file keys")
		mailPin := flags.String("mail-binding-hash", "", "expected mail-only custody binding digest")
		flags.Parse(os.Args[2:])
		if flags.NArg() != 0 {
			log.Fatal("unexpected custody arguments")
		}
		count, err := custody.Prepare(*source, *destination, strings.Split(*files, ","))
		if err != nil {
			log.Fatal(err)
		}
		if *mailPin != "" {
			if err = eighti.VerifyMailSnapshot(*destination, *mailPin); err != nil {
				log.Fatal(err)
			}
		}
		fmt.Printf("custody snapshot prepared: %d files\n", count)
		return
	}

	ctx := context.Background()
	r, e := eighti.Open(ctx, os.Getenv("EIGHTI_DATABASE_URL"))
	if e != nil {
		log.Fatal(e)
	}
	defer r.Close()
	if path := os.Getenv("EIGHTI_UPSTREAM_BINDINGS_FILE"); path != "" {
		raw, err := os.ReadFile(path)
		if err != nil {
			log.Fatal("upstream binding file unavailable")
		}
		var bindings map[string]eighti.UpstreamBinding
		if json.Unmarshal(raw, &bindings) != nil || r.ConfigureUpstreams(bindings) != nil {
			log.Fatal("invalid upstream binding configuration")
		}
	}
	auth, e := eighti.NewOIDC(ctx, os.Getenv("EIGHTI_OIDC_ISSUER"), os.Getenv("EIGHTI_OIDC_AUDIENCE"), os.Getenv("EIGHTI_ORGANIZATION_RESOLVER"))
	if e != nil {
		log.Fatal(e)
	}
	if origin := os.Getenv("EIGHTI_STALWART_ORIGIN"); origin != "" {
		if e = r.ConfigureStalwart(eighti.StalwartConfig{Origin: origin, CredentialFiles: credentialFiles()}); e != nil {
			log.Fatal(e)
		}
	}
	auth.IdentityRPC = os.Getenv("EIGHTI_ORGANIZATION_RESOLVER_MODE") != "json"
	if value := os.Getenv("EIGHTI_INSTALLATION_AUTHORITY"); value != "" {
		var a eighti.InstallationAuthority
		if json.Unmarshal([]byte(value), &a) != nil || r.ConfigureInstallation(a) != nil {
			log.Fatal("invalid installation authority")
		}
	}
	if value := os.Getenv("EIGHTI_PUBLIC_DIRECTORY"); value != "" {
		var public eighti.PublicDirectory
		if json.Unmarshal([]byte(value), &public) != nil || r.ConfigurePublicDirectory(public) != nil {
			log.Fatal("invalid public directory")
		}
	}
	if raw := os.Getenv("EIGHTI_NODE_AUTHORITY"); raw != "" {
		var authority eighti.NodeAuthority
		if json.Unmarshal([]byte(raw), &authority) != nil || r.EnableNodes(authority) != nil {
			log.Fatal("invalid node authority")
		}
	}
	if origin := os.Getenv("EIGHTI_PUBLIC_ORIGIN"); origin != "" {
		if e = r.EnablePlugin(origin, os.Getenv("EIGHTI_OIDC_ISSUER")); e != nil {
			log.Fatal(e)
		}
	}
	addr := os.Getenv("EIGHTI_LISTEN")
	if addr == "" {
		addr = ":8080"
	}
	native := loginHandler(r.Handler(auth), os.Getenv("EIGHTI_OIDC_ISSUER"), os.Getenv("EIGHTI_USERHUB_CLIENT_ID"), os.Getenv("EIGHTI_PUBLIC_ORIGIN"))
	native = ownerEntry(native, auth, os.Getenv("EIGHTI_OIDC_ISSUER"), os.Getenv("EIGHTI_USERHUB_CLIENT_ID"), os.Getenv("EIGHTI_PUBLIC_ORIGIN"))
	handler, e := r.WithDirectoryInvocation(native, os.Getenv("EIGHTI_DIRECTORY_AUTHORITY"))
	if e != nil {
		log.Fatal(e)
	}
	if os.Getenv("EIGHTI_PLUGIN_MCP") == "true" {
		reads, err := r.ShadowReads(os.Getenv("EIGHTI_DIRECTORY_AUTHORITY"))
		if err != nil || !auth.IdentityRPC || os.Getenv("EIGHTI_OIDC_ISSUER") != "https://db-rw.re8ch.com/auth/v1" {
			log.Fatal("8i plugin requires the configured Re8ch installation")
		}
		handler = pluginResource(handler, catalogadapter.ShadowHandler(auth, reads))
	}
	if os.Getenv("EIGHTI_SHADOW_MCP") == "true" {
		reads, err := r.ShadowReads(os.Getenv("EIGHTI_DIRECTORY_AUTHORITY"))
		if err != nil || !auth.IdentityRPC {
			log.Print("shadow MCP disabled: installation authority required")
		} else {
			// This listener cannot be reached from Service or public ingress.
			srv := &http.Server{Addr: "127.0.0.1:18081", Handler: catalogadapter.ShadowHandler(auth, reads), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 30 * time.Second, IdleTimeout: 30 * time.Second}
			go func() {
				if srv.ListenAndServe() != nil {
					log.Print("shadow MCP listener stopped")
				}
			}()
		}
	}
	log.Fatal((&http.Server{Addr: addr, Handler: handler, ReadHeaderTimeout: 5 * time.Second}).ListenAndServe())
}

func credentialFiles() map[string]string {
	path := os.Getenv("EIGHTI_STALWART_CREDENTIAL_FILES")
	if path == "" {
		return nil
	}
	raw, e := os.ReadFile(path)
	if e != nil {
		log.Fatal("custody mapping unavailable")
	}
	var mapping map[string]string
	if json.Unmarshal(raw, &mapping) != nil {
		log.Fatal("invalid custody mapping")
	}
	return mapping
}
