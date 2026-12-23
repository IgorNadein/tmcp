package mcpproxy

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
	"go.uber.org/zap"
	"go.uber.org/zap/zaptest/observer"
)

func TestAuthorizationSubmissionLog(t *testing.T) {
	core, observed := observer.New(zap.InfoLevel)
	router := gin.New()
	router.Use(authorizationSubmissionLog(zap.New(core)))
	router.POST("/.idp/auth/:id", func(c *gin.Context) {
		if observed.Len() != 1 {
			t.Error("arrival must precede handler")
		}
		c.Status(http.StatusSeeOther)
	})
	router.GET("/.idp/auth/:id", func(c *gin.Context) { c.Status(200) })
	router.POST("/.idp/token", func(c *gin.Context) { c.Status(200) })
	req := httptest.NewRequest(http.MethodPost, "/.idp/auth/synthetic-id?state=synthetic-state", strings.NewReader("synthetic-body"))
	router.ServeHTTP(httptest.NewRecorder(), req)
	entries := observed.All()
	if len(entries) != 2 {
		t.Fatalf("expected arrival and completion; got %d", len(entries))
	}
	if entries[0].Message != "OAuth submission received" || entries[1].Message != "OAuth submission completed" {
		t.Fatal("unexpected log messages")
	}
	a, b := entries[0].ContextMap(), entries[1].ContextMap()
	if a["submission"] != b["submission"] || a["kind"] != "consent" || b["http_status"] != int64(303) {
		t.Fatalf("bad event metadata: %v %v", a, b)
	}
	for _, m := range []map[string]any{a, b} {
		for k := range m {
			switch k {
			case "submission", "kind", "http_status", "elapsed", "context_cancelled":
			default:
				t.Fatalf("unexpected field %s", k)
			}
		}
	}
	router.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(http.MethodGet, "/.idp/auth/test", nil))
	router.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(http.MethodPost, "/.idp/token", nil))
	if observed.Len() != 2 {
		t.Fatal("non-submission requests logged")
	}
}
