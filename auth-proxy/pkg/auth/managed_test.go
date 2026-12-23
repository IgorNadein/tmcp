package auth

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
	"golang.org/x/crypto/bcrypt"
)

func TestManagedEnrollment(t *testing.T) {
	path := filepath.Join(t.TempDir(), "policy.json")
	t.Setenv(managedPolicyEnv, path)
	router := gin.New()
	router.Use(ManagedEnrollment())
	router.Any("/.auth/login", func(c *gin.Context) { c.Status(204) })
	router.GET("/.auth/logout", func(c *gin.Context) { c.Status(204) })
	router.GET("/.idp/auth", func(c *gin.Context) { c.Status(204) })
	router.POST("/.idp/auth/:id", func(c *gin.Context) { c.Status(204) })
	router.POST("/.idp/register", func(c *gin.Context) { c.Status(204) })
	router.POST("/.idp/token", func(c *gin.Context) { c.Status(204) })
	router.POST("/mcp", func(c *gin.Context) { c.Status(204) })
	request := func(method, route, body string, expected int) {
		req := httptest.NewRequest(method, route, strings.NewReader(body))
		req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
		w := httptest.NewRecorder()
		router.ServeHTTP(w, req)
		if w.Code != expected {
			t.Fatalf("%s %s: got %d want %d", method, route, w.Code, expected)
		}
	}
	request(http.MethodGet, "/.auth/login", "", 403)
	request(http.MethodPost, "/.auth/login", "password=test", 403)
	request(http.MethodGet, "/.idp/auth", "", 403)
	request(http.MethodPost, "/.idp/auth/pending", "", 403)
	request(http.MethodPost, "/.idp/register", "", 403)
	request(http.MethodPost, "/.idp/token", "grant_type=authorization_code", 403)
	request(http.MethodPost, "/.idp/token", "grant_type=refresh_token", 204)
	request(http.MethodPost, "/mcp", "", 204)
	request(http.MethodGet, "/.auth/logout", "", 204)
	hash, err := bcrypt.GenerateFromPassword([]byte("test-only-password-1234"), bcrypt.DefaultCost)
	if err != nil {
		t.Fatal(err)
	}
	data, _ := json.Marshal(managedPolicy{Enabled: true, PasswordHash: string(hash)})
	if err = os.WriteFile(path, data, 0600); err != nil {
		t.Fatal(err)
	}
	request(http.MethodGet, "/.auth/login", "", 204)
	request(http.MethodPost, "/.idp/register", "", 204)
	a := &AuthRouter{}
	if len(a.effectivePasswordHashes()) != 1 {
		t.Fatal("managed password unavailable")
	}
	if err = os.WriteFile(path, []byte("{broken"), 0600); err != nil {
		t.Fatal(err)
	}
	request(http.MethodGet, "/.idp/auth", "", 403)
	request(http.MethodPost, "/.idp/token", "grant_type=refresh_token", 204)
	if len(a.effectivePasswordHashes()) != 0 {
		t.Fatal("invalid policy must fail closed")
	}
}
