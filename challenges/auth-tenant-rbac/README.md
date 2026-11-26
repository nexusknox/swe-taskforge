# auth-tenant-rbac — author notes (not shipped to candidates)

**Domain:** multi-tenant document service; HMAC bearer tokens; RBAC + ownership + sharing.

## Seeded defects

| Criterion | Defect in `starter/` | Why it is realistic |
|-----------|----------------------|---------------------|
| AC2 | `expected.startswith(signature)` — a *prefix* comparison. An empty or truncated signature is accepted; non-ASCII payloads crash with `UnicodeEncodeError`. | Hand-rolled token verification that "compares the signature" without `hmac.compare_digest`. |
| AC3 | `if "exp" in claims and claims["exp"] < now` — expiry optional, off-by-one at `now == exp`, and non-integer `exp` values crash or never expire. | Legacy tokens without `exp`; boundary written as `<` instead of `<=`. |
| AC4 | `principal.role >= minimum.value` — roles compared **as strings**: `"viewer" >= "editor"` is true and `"admin" >= "editor"` is false. Unknown roles such as `"superuser"` gain editor rights. | Enum-to-string comparison; works for whichever roles the author happened to try. |
| AC5 | `if role != "admin" and tenant != doc.tenant` — admins bypass tenant isolation (read, list, delete across tenants). | "Admins can see everything" written before multi-tenancy. |

AC1 and AC6 pass on the starter. They exist so a candidate who "fixes" the bugs by
over-restricting (e.g. denying all admin actions) is caught.

## Reference fix (2 files)

`tokens.py` (constant-time full compare, mandatory integer `exp`, `now >= exp`,
role allow-list, ASCII check) and `policy.py` (explicit role ranks; tenant check for everyone).

## Hidden tests guard against

* fixing only the truncated case (empty signature, foreign key, non-ASCII);
* fixing only the boundary (missing / string / bool / float `exp`; injected clock);
* fixing viewers but breaking admins (admin create + update);
* fixing `get` but not `list_visible` / `delete`;
* treating `user_id` as globally unique (same id in another tenant).
