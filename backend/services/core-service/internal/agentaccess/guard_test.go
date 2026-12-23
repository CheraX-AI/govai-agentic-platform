package agentaccess

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"

	"github.com/CheraX-AI/govai-agentic-platform/backend/services/core-service/internal/citizen"
)

func guardedRouter(access *Access, seen *citizen.Owner) *gin.Engine {
	gin.SetMode(gin.TestMode)

	router := gin.New()
	router.GET("/internal/v1/profile", access.Guard(citizen.ScopeProfileRead), func(c *gin.Context) {
		if owner, ok := citizen.OwnerFrom(c.Request.Context()); ok {
			*seen = owner
		}

		c.Status(http.StatusNoContent)
	})

	return router
}

func guardRequest(router *gin.Engine, headers map[string][]string) *httptest.ResponseRecorder {
	request := httptest.NewRequest(http.MethodGet, "/internal/v1/profile", nil)
	for name, values := range headers {
		for _, value := range values {
			request.Header.Add(name, value)
		}
	}

	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, request)

	return recorder
}

func TestGuardRefusesMissingOrWrongServiceToken(t *testing.T) {
	access := testAccess(t, testKey(1), testNow)
	ticket, _ := access.Mint(testIssuer, testSubject, "", testNow.Add(30*time.Second))
	var seen citizen.Owner
	router := guardedRouter(access, &seen)

	cases := map[string]map[string][]string{
		"missing":    {TicketHeader: {ticket}},
		"wrong":      {"Authorization": {"Bearer wrong"}, TicketHeader: {ticket}},
		"two":        {"Authorization": {"Bearer " + testToken, "Bearer " + testToken}, TicketHeader: {ticket}},
		"not bearer": {"Authorization": {testToken}, TicketHeader: {ticket}},
	}

	for name, headers := range cases {
		recorder := guardRequest(router, headers)
		if recorder.Code != 401 || !strings.Contains(recorder.Body.String(), `"code":"unauthorized"`) {
			t.Fatalf("%s: got %d %s", name, recorder.Code, recorder.Body.String())
		}
	}
}

func TestGuardRefusesBadTicketsAndScopes(t *testing.T) {
	access := testAccess(t, testKey(1), testNow)
	ticket, _ := access.Mint(testIssuer, testSubject, "", testNow.Add(30*time.Second))
	narrow := signed(testKey(1), `{"iss":"`+testIssuer+`","sub":"`+testSubject+`","scopes":["drafts:read"],"exp":`+itoa(testNow.Add(30*time.Second).Unix())+`}`)
	var seen citizen.Owner
	router := guardedRouter(access, &seen)
	bearer := "Bearer " + testToken

	recorder := guardRequest(router, map[string][]string{"Authorization": {bearer}})
	if recorder.Code != 401 || !strings.Contains(recorder.Body.String(), `"code":"ticket_invalid"`) {
		t.Fatalf("missing ticket: got %d %s", recorder.Code, recorder.Body.String())
	}

	recorder = guardRequest(router, map[string][]string{"Authorization": {bearer}, TicketHeader: {ticket, ticket}})
	if recorder.Code != 401 {
		t.Fatalf("two tickets: got %d", recorder.Code)
	}

	recorder = guardRequest(router, map[string][]string{"Authorization": {bearer}, TicketHeader: {narrow}})
	if recorder.Code != 403 || !strings.Contains(recorder.Body.String(), `"code":"ticket_scope"`) {
		t.Fatalf("wrong scope: got %d %s", recorder.Code, recorder.Body.String())
	}
}

func TestGuardPutsTheTicketOwnerInTheContext(t *testing.T) {
	access := testAccess(t, testKey(1), testNow)
	ticket, _ := access.Mint(testIssuer, testSubject, "", testNow.Add(30*time.Second))
	var seen citizen.Owner
	router := guardedRouter(access, &seen)

	recorder := guardRequest(router, map[string][]string{"Authorization": {"Bearer " + testToken}, TicketHeader: {ticket}})
	if recorder.Code != http.StatusNoContent {
		t.Fatalf("got %d", recorder.Code)
	}

	if seen.Issuer != testIssuer || seen.Subject != testSubject {
		t.Fatal("the handler did not see the ticket's owner")
	}
}
