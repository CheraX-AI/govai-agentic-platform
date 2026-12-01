package tech.govailk.expiry;

import java.time.Instant;
import java.net.URI;
import java.io.InputStream;
import java.io.IOException;
import java.util.Map;
import java.util.Objects;
import java.util.regex.Pattern;
import jakarta.persistence.EntityManager;
import jakarta.persistence.LockModeType;
import jakarta.ws.rs.BadRequestException;
import jakarta.ws.rs.Consumes;
import jakarta.ws.rs.ForbiddenException;
import jakarta.ws.rs.GET;
import jakarta.ws.rs.NotAuthorizedException;
import jakarta.ws.rs.NotFoundException;
import jakarta.ws.rs.POST;
import jakarta.ws.rs.Path;
import jakarta.ws.rs.PathParam;
import jakarta.ws.rs.Produces;
import jakarta.ws.rs.core.MediaType;
import jakarta.ws.rs.core.Response;
import jakarta.ws.rs.ext.Provider;
import org.keycloak.Config;
import org.keycloak.connections.jpa.JpaConnectionProvider;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.KeycloakSessionFactory;
import org.keycloak.models.RealmModel;
import org.keycloak.models.UserManager;
import org.keycloak.models.UserModel;
import org.keycloak.models.jpa.entities.UserEntity;
import org.keycloak.models.utils.KeycloakModelUtils;
import org.keycloak.services.managers.AppAuthManager;
import org.keycloak.services.managers.AuthenticationManager.AuthResult;
import org.keycloak.services.resource.RealmResourceProvider;
import org.keycloak.services.resource.RealmResourceProviderFactory;
import org.keycloak.services.resources.admin.AdminAuth;
import org.keycloak.services.resources.admin.fgap.AdminPermissions;
import org.keycloak.util.JsonSerialization;

/** Version-pinned, opt-in endpoint for the registration service account only. */
public final class ExpiryResourceFactory implements RealmResourceProviderFactory {
    public static final String PROTOCOL = "govai-registration-expiry-v1";
    @Override public String getId() { return "govai-registration-expiry"; }
    @Override public RealmResourceProvider create(KeycloakSession session) {
        return new RealmResourceProvider() {
            @Override public Object getResource() { return new Resource(session); }
            @Override public void close() { }
        };
    }
    @Override public void init(Config.Scope config) { }
    @Override public void postInit(KeycloakSessionFactory factory) { }
    @Override public void close() { }

    @Provider
    @Produces(MediaType.APPLICATION_JSON)
    public static final class Resource {
        private static final Pattern SEGMENT = Pattern.compile("[A-Za-z0-9_-]{1,128}");
        private static final String MARKER = "govai_registration_operation";
        private final KeycloakSession session;
        public Resource(KeycloakSession session) { this.session = session; }

        private AuthResult authorize() {
            RealmModel realm = session.getContext().getRealm();
            String clientId = realm.getAttribute("govai.expiry.client-id");
            if (clientId == null || clientId.isBlank()) throw new NotFoundException();
            // Do not enable deletion unless expired links have a safe recovery route.
            try {
                URI registration = URI.create(realm.getAttribute("govai.registration-url"));
                if (!"https".equals(registration.getScheme()) || registration.getHost() == null
                        || registration.getUserInfo() != null || registration.getFragment() != null
                        || !"/register".equals(registration.getPath()) || !"reason=expired".equals(registration.getQuery())
                        || !"govai-registration".equals(realm.getLoginTheme())) throw new NotFoundException();
            } catch (IllegalArgumentException | NullPointerException e) {
                throw new NotFoundException();
            }
            AuthResult auth = new AppAuthManager.BearerTokenAuthenticator(session).authenticate();
            if (auth == null) throw new NotAuthorizedException("Bearer");
            if (auth.client() == null || auth.user() == null
                    || !clientId.equals(auth.client().getClientId())
                    || !Objects.equals(auth.user().getServiceAccountClientLink(), auth.client().getId())) {
                throw new ForbiddenException();
            }
            return auth;
        }

        @GET public Response capabilities() {
            authorize();
            return Response.ok(Map.of("protocol", PROTOCOL, "transactional", true)).header("Cache-Control", "no-store").build();
        }

        @POST @Path("users/{subject}/expire") @Consumes(MediaType.APPLICATION_JSON)
        public Response expire(@PathParam("subject") String subject, InputStream input) {
            AuthResult auth = authorize();
            // Authenticate before parsing, and bound this internal request body.
            Map<?, ?> body;
            try {
                byte[] raw = input.readNBytes(1025);
                if (raw.length > 1024) throw new BadRequestException();
                body = JsonSerialization.readValue(raw, Map.class);
            } catch (IOException e) {
                throw new BadRequestException();
            }
            if (!SEGMENT.matcher(subject).matches() || body == null || body.size() != 1
                    || !(body.get("operation_id") instanceof String operation)
                    || !SEGMENT.matcher(operation).matches()) throw new BadRequestException();
            RealmModel realm = session.getContext().getRealm();
            EntityManager em = session.getProvider(JpaConnectionProvider.class).getEntityManager();

            // Keep the authoritative row locked through Keycloak's transaction.
            // Verification committed first is observed; later writes cannot
            // commit a verified account after its row has been removed.
            UserEntity entity = em.find(UserEntity.class, subject, LockModeType.PESSIMISTIC_WRITE);
            if (entity == null || !realm.getId().equals(entity.getRealmId())) throw new NotFoundException();
            em.refresh(entity, LockModeType.PESSIMISTIC_WRITE);
            if (entity.getFederationLink() != null || entity.getServiceAccountClientLink() != null) throw new ForbiddenException();
            var markers = entity.getAttributes().stream().filter(a -> MARKER.equals(a.getName())).toList();
            if (markers.size() != 1 || !operation.equals(markers.get(0).getValue())) throw new ForbiddenException();
            UserModel user = session.users().getUserById(realm, subject);
            if (user == null) throw new NotFoundException();
            AdminPermissions.evaluator(session, realm,
                    new AdminAuth(realm, auth.token(), auth.user(), auth.client())).users().requireManage(user);
            String group = realm.getAttribute("govai.expiry.group-path");
            if (group == null || user.getGroupsStream().noneMatch(g -> group.equals(KeycloakModelUtils.buildGroupPath(g)))) throw new ForbiddenException();
            if (entity.isEmailVerified()) return result("verified");
            Long created = entity.getCreatedTimestamp();
            if (created == null || created > Instant.now().minusSeconds(15 * 60).toEpochMilli()) return result("not_due");
            if (!new UserManager(session).removeUser(realm, user)) throw new BadRequestException();
            em.flush();
            return result("deleted");
        }

        private Response result(String state) {
            return Response.ok(Map.of("status", state)).header("Cache-Control", "no-store").build();
        }
    }
}
