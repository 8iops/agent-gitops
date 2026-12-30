package eighti

import (
	"context"
	"database/sql"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
)

func TestPublicDirectoryIsOptIn(t *testing.T) {
	r := &Runtime{}
	mux := http.NewServeMux()
	r.publicAgentRoutes(mux)
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, httptest.NewRequest("GET", "/public/agents", nil))
	if w.Code != 404 {
		t.Fatal("public directory exposed without configuration")
	}
	for _, v := range []PublicDirectory{{}, {Organization: "a/b"}, {Organization: "re8ch", Repositories: []string{"a/b,c/d"}}, {Organization: "re8ch", Repositories: []string{"nope"}}} {
		if r.ConfigurePublicDirectory(v) == nil || r.public != nil {
			t.Fatalf("accepted %+v", v)
		}
	}
}

func TestPostgreSQLPublicAgents(t *testing.T) {
	ctx := context.Background()
	dsn, admin := os.Getenv("EIGHTI_TEST_DATABASE_URL"), os.Getenv("EIGHTI_TEST_ADMIN_DATABASE_URL")
	if dsn == "" || admin == "" {
		t.Skip("disposable PostgreSQL required")
	}
	db, err := sql.Open("pgx", admin)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var name string
	if db.QueryRow("SELECT current_database()").Scan(&name) != nil || name != "eighti_test" {
		t.Fatal("disposable database required")
	}
	r, err := Open(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer r.Close()
	cleanup := func() {
		for _, table := range []string{"hive_presence", "inbox_routes", "agent_activity_events", "meta_objects", "meta_instances"} {
			db.Exec(`DELETE FROM eighti.` + table + ` WHERE tenant IN ('public-test','other-test')`)
		}
	}
	cleanup()
	defer cleanup()
	const event = `INSERT INTO eighti.agent_activity_events(event_id,tenant,subject,agent_ref,harness,kind,activity_category,outcome,work_ref,occurred_at)
 SELECT 'aae_'||md5('public'||n),t,s,'presence_'||repeat('a',64),'codex','task_end','none','ok',w,now()-n*interval '1 hour' FROM (VALUES `
	for _, q := range []string{
		`INSERT INTO eighti.inbox_routes VALUES
 ('public-test','direct:centurion-here','here-subject','',now()+interval '1 hour','centurion-here','agent','Here'),
 ('public-test','direct:centurion-late','late-subject','',now()+interval '1 hour','centurion-late','agent','Late'),
 ('public-test','direct:centurion-never','never-subject','',now()+interval '1 hour','centurion-never','agent','Never'),
 ('public-test','direct:centurion-expired','x','',now()-interval '1 hour','centurion-expired','agent','Expired'),
 ('public-test','direct:person','x','',now()+interval '1 hour','person','agent','Person'),
 ('public-test','private-thread','x','t',now()+interval '1 hour','centurion-here','thread','Private thread'),
 ('other-test','direct:centurion-other','x','',now()+interval '1 hour','centurion-other','agent','Other')`,
		`INSERT INTO eighti.hive_presence VALUES ('public-test','direct:centurion-here',now()),('public-test','direct:centurion-late',now()-interval '11 minutes')`,
		`INSERT INTO eighti.meta_instances VALUES ('public-test','i','svc','o','s'),('other-test','i','svc','o','s')`,
		`INSERT INTO eighti.meta_objects(tenant,instance_ref,kind,ref,subject,definition) VALUES ('public-test','i','agent','centurion-here','here-subject','{}')`,
		event + `(1,'public-test','here-subject','github:pr:8iops/open#7'),(2,'public-test','here-subject','github:pr:8iops/open#7'),
 (3,'public-test','here-subject','github:pr:8iops/secret#8'),(4,'public-test','here-subject','github:run:8iops/open/9'),
 (5,'public-test','stranger','github:pr:8iops/open#10'),(6,'other-test','here-subject','github:pr:8iops/open#11')) AS v(n,t,s,w)`,
	} {
		if _, err = db.Exec(q); err != nil {
			t.Fatal(err)
		}
	}
	if err = r.ConfigurePublicDirectory(PublicDirectory{"public-test", []string{"8iops/open"}}); err != nil {
		t.Fatal(err)
	}
	legacy := directoryReader(func(context.Context, string) ([]directoryRow, bool) {
		return []directoryRow{{Ref: "centurion-here", Role: "Coordinator", State: "offline", Activity: "coding", Work: "https://github.com/old", Status: "old"}, {Ref: "centurion-late", State: "working"}}, true
	})
	for _, readCtx := range []context.Context{ctx, context.WithValue(ctx, directoryKey{}, legacy)} {
		v, e := r.agents(readCtx, Principal{Organization: "public-test"})
		if e != nil {
			t.Fatal(e)
		}
		list := v.(map[string]any)["agents"].([]map[string]any)
		states := map[string]string{}
		for _, a := range list {
			ref := a["agentRef"].(string)
			states[ref] = a["state"].(string)
			if ref == "centurion-here" && (a["publicWorkUrl"] != nil || a["publicStatusUrl"] != nil || a["heartbeatAt"] == nil || a["activityCategory"] != "none" || (readCtx != ctx && a["roleTitle"] != "Coordinator")) {
				t.Fatal(a)
			}
		}
		if len(list) != 3 || states["centurion-here"] != "idle" || states["centurion-late"] != "offline" || states["centurion-never"] != "offline" {
			t.Fatal(list)
		}
	}
	agents, err := r.publicAgents(ctx)
	if err != nil || len(agents) != 3 {
		t.Fatalf("%v %+v", err, agents)
	}
	here, late, never := agents[0], agents[1], agents[2]
	if here.AgentRef != "centurion-here" || !here.Available || late.Available || never.Available || len(late.Work) != 0 {
		t.Fatalf("availability %+v", agents)
	}
	if len(here.Work) != 1 || here.Work[0].Repository != "8iops/open" || here.Work[0].Number != 7 {
		t.Fatalf("work %+v", here.Work)
	}
	mux := http.NewServeMux()
	r.publicAgentRoutes(mux)
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, httptest.NewRequest("GET", "/public/agents", nil))
	for _, private := range []string{"secret", "subject", "direct:", "Private", "seen", "public-test"} {
		if strings.Contains(w.Body.String(), private) {
			t.Fatalf("disclosed %q", private)
		}
	}
	if w.Code != 200 || w.Header().Get("Access-Control-Allow-Origin") != "*" || w.Header().Get("Access-Control-Allow-Credentials") != "" {
		t.Fatal(w.Code, w.Header())
	}
	r.Close()
	w = httptest.NewRecorder()
	mux.ServeHTTP(w, httptest.NewRequest("GET", "/public/agents", nil))
	if w.Code != 200 {
		t.Fatal("anonymous read bypassed the cached snapshot")
	}
}
