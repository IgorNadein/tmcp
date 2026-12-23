package auth

import (
	"encoding/json"
	"io"
	"net/http"
	"os"
	"strings"

	"github.com/gin-gonic/gin"
	"golang.org/x/crypto/bcrypt"
)

// A managed policy is optional. When configured, an unreadable or invalid
// policy fails closed for interactive enrollment, not for existing tokens.
const managedPolicyEnv = "TERMUX_AUTH_POLICY_FILE"

type managedPolicy struct {
	Enabled      bool   `json:"enabled"`
	PasswordHash string `json:"password_hash"`
}

func readManagedPolicy() (managedPolicy, bool) {
	path := os.Getenv(managedPolicyEnv)
	if path == "" {
		return managedPolicy{}, false
	}
	file, err := os.Open(path)
	if err != nil {
		return managedPolicy{}, true
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, 4097))
	var policy managedPolicy
	if err != nil || len(data) > 4096 || json.Unmarshal(data, &policy) != nil {
		return managedPolicy{}, true
	}
	if policy.Enabled {
		cost, err := bcrypt.Cost([]byte(policy.PasswordHash))
		if err != nil || cost < bcrypt.DefaultCost || cost > 14 {
			return managedPolicy{}, true
		}
	}
	return policy, true
}

func (a *AuthRouter) effectivePasswordHashes() []string {
	policy, managed := readManagedPolicy()
	if !managed {
		return a.passwordHash
	}
	if !policy.Enabled {
		return nil
	}
	return []string{policy.PasswordHash}
}

// ManagedEnrollment gates new authorizations and registration, including
// previously opened consent forms and outstanding authorization codes.
// Refresh grants still go through the ordinary OAuth validator.
func ManagedEnrollment() gin.HandlerFunc {
	return func(c *gin.Context) {
		policy, managed := readManagedPolicy()
		if !managed || policy.Enabled {
			c.Next()
			return
		}
		path := c.Request.URL.Path
		login := strings.HasPrefix(path, "/.auth/") && path != LogoutEndpoint
		authorization := path == "/.idp/auth" || strings.HasPrefix(path, "/.idp/auth/")
		registration := path == "/.idp/register"
		newGrant := path == "/.idp/token" && c.PostForm("grant_type") != "refresh_token"
		if login || authorization || registration || newGrant {
			c.Header("Cache-Control", "no-store")
			c.AbortWithStatusJSON(http.StatusForbidden, gin.H{"error": "access_denied", "error_description": "New client authorization is disabled"})
			return
		}
		c.Next()
	}
}
