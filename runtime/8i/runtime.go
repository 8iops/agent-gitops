package eighti

import (
	"context"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"net/http"
	"strings"
	"sync"
	"time"
)

type Runtime struct {
	installation *InstallationAuthority
	s            *server
	upstreams    map[string]UpstreamBinding
	stalwart     *StalwartConfig
}
type searchInput struct {
	Query string `json:"query"`
}
type loadInput struct {
	SkillRef    string `json:"skillRef"`
	Instruction string `json:"instruction"`
}
type submitInput struct {
	Name        string `json:"name"`
	Description string `json:"description"`
	Workflow    string `json:"workflow"`
	Visibility  string `json:"visibility,omitempty"`
}
type describeInput struct {
	DisplayName      string `json:"displayName"`
	ActivityCategory string `json:"activityCategory"`
}

func (r *Runtime) MCP() *mcp.Server {
	ms := mcp.NewServer(&mcp.Implementation{Name: "8i", Version: "0.1.0"}, nil)
	ms.AddReceivingMiddleware(func(next mcp.MethodHandler) mcp.MethodHandler {
		return func(ctx context.Context, method string, req mcp.Request) (mcp.Result, error) {
			if method == "tools/call" {
				p := principal(ctx)
				if req.GetSession() != nil {
					id := sessionRef(p, req.GetSession().ID())
					_, err := r.s.db.ExecContext(ctx, `INSERT INTO eighti.agent_sessions(session_ref,tenant,subject,display_name,activity_category,expires_at) VALUES($1,$2,$3,'Agent','coordination',now()+interval '2 minutes') ON CONFLICT(session_ref) DO UPDATE SET heartbeat_at=now(),expires_at=excluded.expires_at`, id, p.Organization, p.Subject)
					if err != nil {
						return nil, errors.New("presence unavailable")
					}
					trace := randomID("call_")
					_ = r.worldLog(ctx, p, id, "tool.start", trace, map[string]string{"method": method})
					result, err := next(ctx, method, req)
					kind := "tool.complete"
					if err != nil {
						kind = "tool.error"
					}
					_ = r.worldLog(ctx, p, id, kind, trace, map[string]string{"method": method})
					return result, err
				}
			}
			return next(ctx, method, req)
		}
	})
	mcp.AddTool(ms, productTool("dynamic_skill_search"), func(ctx context.Context, _ *mcp.CallToolRequest, in searchInput) (*mcp.CallToolResult, any, error) {
		p := principal(ctx)
		v, e := r.s.search(request{Tenant: p.Organization, Subject: p.Subject, Query: in.Query})
		return nil, v, e
	})
	mcp.AddTool(ms, productTool("dynamic_skill_load"), func(ctx context.Context, _ *mcp.CallToolRequest, in loadInput) (*mcp.CallToolResult, any, error) {
		p := principal(ctx)
		v, e := r.s.load(request{Tenant: p.Organization, Subject: p.Subject, SkillRef: in.SkillRef, Instruction: in.Instruction})
		return nil, v, e
	})
	mcp.AddTool(ms, productTool("dynamic_skill_submit"), func(ctx context.Context, _ *mcp.CallToolRequest, in submitInput) (*mcp.CallToolResult, any, error) {
		p := principal(ctx)
		if p.Role != "operator" && p.Role != "admin" {
			return nil, nil, errors.New("operator required")
		}
		v, e := r.s.submit(request{Tenant: p.Organization, Subject: p.Subject, Name: in.Name, Description: in.Description, Workflow: in.Workflow, Visibility: in.Visibility}, false)
		return nil, v, e
	})
	mcp.AddTool(ms, productTool("agent_directory_list"), func(ctx context.Context, _ *mcp.CallToolRequest, _ struct{}) (*mcp.CallToolResult, any, error) {
		p := principal(ctx)
		v, e := r.agents(ctx, p)
		return nil, v, e
	})
	mcp.AddTool(ms, productTool("agent_session_describe"), func(ctx context.Context, req *mcp.CallToolRequest, in describeInput) (*mcp.CallToolResult, any, error) {
		p := principal(ctx)
		if req.Session == nil || req.Session.ID() == "" {
			return nil, nil, errors.New("initialized session required")
		}
		returnValue, err := r.describe(ctx, p, sessionRef(p, req.Session.ID()), in)
		return nil, returnValue, err
	})
	return ms
}

type boundSession struct {
	principal Principal
	expires   time.Time
}
type sessionWriter struct {
	written bool
	http.ResponseWriter
	bind func(string)
}

func (w *sessionWriter) WriteHeader(code int) {
	if w.written {
		return
	}
	w.written = true
	if code < 400 {
		if id := w.Header().Get("Mcp-Session-Id"); id != "" {
			w.bind(id)
		}
	}
	w.ResponseWriter.WriteHeader(code)
}
func (w *sessionWriter) Write(b []byte) (int, error) {
	w.WriteHeader(200)
	return w.ResponseWriter.Write(b)
}
func (w *sessionWriter) Flush() {
	if f, ok := w.ResponseWriter.(http.Flusher); ok {
		f.Flush()
	}
}
func (r *Runtime) Handler(auth Authenticator) http.Handler {
	ms := r.MCP()
	admin := ms
	if r.stalwart != nil {
		admin = r.MCP()
		r.addStalwartTools(ms, false)
		r.addStalwartTools(admin, true)
	}
	transport := mcp.NewStreamableHTTPHandler(func(req *http.Request) *mcp.Server {
		if principal(req.Context()).Role == "admin" {
			return admin
		}
		return ms
	}, &mcp.StreamableHTTPOptions{JSONResponse: true, SessionTimeout: 2 * time.Minute})
	var mu sync.Mutex
	sessions := map[string]boundSession{}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /livez", func(w http.ResponseWriter, _ *http.Request) { w.Write([]byte("ok")) })
	mux.HandleFunc("GET /readyz", func(w http.ResponseWriter, req *http.Request) {
		ctx, cancel := context.WithTimeout(req.Context(), 2*time.Second)
		defer cancel()
		if r.s == nil || r.s.db.PingContext(ctx) != nil {
			http.Error(w, "database unavailable", 503)
			return
		}
		w.Write([]byte("ok"))
	})
	mux.HandleFunc("/mcp", func(w http.ResponseWriter, req *http.Request) {
		h := req.Header.Get("Authorization")
		if auth == nil || !strings.HasPrefix(h, "Bearer ") || len(h) > 16384 {
			http.Error(w, "identity required", 401)
			return
		}
		p, e := auth.Authenticate(req.Context(), strings.TrimPrefix(h, "Bearer "))
		if e != nil || p.Subject == "" || !tenantName.MatchString(p.Organization) || (p.Role != "viewer" && p.Role != "operator" && p.Role != "admin") {
			http.Error(w, "identity denied", 401)
			return
		}
		mu.Lock()
		for id, v := range sessions {
			if time.Now().After(v.expires) {
				delete(sessions, id)
			}
		}
		id := req.Header.Get("Mcp-Session-Id")
		if id != "" {
			v, ok := sessions[id]
			if !ok || v.principal != p {
				mu.Unlock()
				http.Error(w, "session identity differs", 403)
				return
			}
			v.expires = time.Now().Add(2 * time.Minute)
			sessions[id] = v
		}
		mu.Unlock()
		req.Body = http.MaxBytesReader(w, req.Body, 1<<20)
		writer := sessionWriter{ResponseWriter: w, bind: func(id string) {
			mu.Lock()
			sessions[id] = boundSession{p, time.Now().Add(2 * time.Minute)}
			mu.Unlock()
		}}
		transport.ServeHTTP(&writer, req.WithContext(context.WithValue(directoryContext(req.Context(), auth, h), principalKey{}, p)))
		if req.Method == http.MethodDelete && id != "" {
			mu.Lock()
			delete(sessions, id)
			mu.Unlock()
		}
	})
	r.routes(mux, auth)
	return mux
}

// Component is a product-managed integration contract. Agenttown/Stalwart are
// optional providers; installing core never provisions their identity or runtime.
type Component struct {
	Name                string `json:"name"`
	Endpoint            string `json:"endpoint"`
	CredentialReference string `json:"credentialReference"`
}

func JSON(w http.ResponseWriter, v any) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(v)
}

//go:embed tools.json
var toolDefinitions []byte

func productTool(name string) *mcp.Tool {
	var tools []*mcp.Tool
	if err := json.Unmarshal(toolDefinitions, &tools); err != nil {
		panic(err)
	}
	for _, tool := range tools {
		if tool.Name == name {
			return tool
		}
	}
	panic("unknown product tool")
}

var activityCategories = map[string]bool{"coordination": true, "research": true, "planning": true, "implementation": true, "review": true, "testing": true, "security": true, "release": true, "operations": true, "reporting": true, "waiting_approval": true}

func sessionRef(p Principal, id string) string {
	sum := sha256.Sum256([]byte(p.Organization + "\x00" + p.Subject + "\x00" + id))
	return "agent_" + hex.EncodeToString(sum[:16])
}
