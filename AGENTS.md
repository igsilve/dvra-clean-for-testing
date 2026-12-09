<!-- SDE-SECURITY-HARDENING-START -->

# Security Hardening Plan

Generated from SD Elements. Each countermeasure below has a task recipe under `skills/`.
Work one skill file at a time and update its `**Status:**` line as you go.

## Project Overview

| Field | Value |
| --- | --- |
| Application | dvra-clean-for-testing |
| Business Unit | dvra |
| SD Elements Project | [NUM-398-3-SKILLS](http://localhost:3000/bunits/dvra/dvra-clean-for-testing/num-398-3-skills/) |
| Project ID | 10 |
| Total Countermeasures | 117 |
| Source | Codebase |
| Skill Files | 108 |

## Countermeasure Summary by Category

| Category | Count | Produces Skill Files |
| --- | --- | --- |
| CODE_FIX | 98 | Yes |
| ML_CODE | 0 | Yes |
| ML_DOC | 0 | Yes |
| PROCESS | 9 | No (noted in SD Elements) |
| INFRA | 10 | Yes |
| **Total** | **117** | |

## Countermeasures by Domain

### api-security

16 skill file(s).

| ID | Title | Skill File | Priority | Category | Status | Source |
| --- | --- | --- | --- | --- | --- | --- |
| T7365 | Rate-limit authentication and expensive endpoints (FastAPI) | `skills/api-security/T7365-rate-limit-authentication-and-expensive-endpoints-fastapi/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T7358 | Constrain responses with response_model to prevent sensitive-data exposure (FastAPI) | `skills/api-security/T7358-constrain-responses-with-response-model-to-prevent-sensiti/SKILL.md` | 9 | CODE_FIX | Applied | TEMPLATE |
| T7367 | Validate the Origin and authenticate every WebSocket handshake (FastAPI) | `skills/api-security/T7367-validate-the-origin-and-authenticate-every-websocket-hands/SKILL.md` | 9 | CODE_FIX | Applied | TEMPLATE |
| T257 | Secure cross origin resource sharing (CORS) | `skills/api-security/T257-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA9522 |
| T536 | Restrict the size of incoming messages in services | `skills/api-security/T536-restrict-the-size-of-incoming-messages-in-services/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T1362 | Perform message throttling in Web APIs | `skills/api-security/T1362-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA9329 |
| T7361 | Configure CORS with explicit origins and never wildcard with credentials (FastAPI) | `skills/api-security/T7361-configure-cors-with-explicit-origins-and-never-wildcard-wi/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T7363 | Add security response headers via middleware (FastAPI) | `skills/api-security/T7363-add-security-response-headers-via-middleware-fastapi/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T7364 | Enforce request-body and upload size limits to resist memory-exhaustion DoS (FastAPI) | `skills/api-security/T7364-enforce-request-body-and-upload-size-limits-to-resist-memo/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T7375 | Keep blocking work off the async event loop (FastAPI) | `skills/api-security/T7375-keep-blocking-work-off-the-async-event-loop-fastapi/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T29 | Use anti-Cross-Site Request Forgery (CSRF) tokens | `skills/api-security/T29-python/SKILL.md` | 7 | CODE_FIX | Applied | LIBRARY:TA9301 |
| T66 | Prevent web pages from being loaded inside iFrame | `skills/api-security/T66-prevent-web-pages-from-being-loaded-inside-iframe/SKILL.md` | 7 | CODE_FIX | Applied | TEMPLATE |
| T166 | Protect against JSON hijacking | `skills/api-security/T166-python/SKILL.md` | 7 | CODE_FIX | Applied | LIBRARY:TA9317 |
| T2139 | Prevent information exposure through APIs | `skills/api-security/T2139-python/SKILL.md` | 7 | CODE_FIX | Applied | LIBRARY:TA9362 |
| T2600 | Control the result set size returned by a query | `skills/api-security/T2600-control-the-result-set-size-returned-by-a-query/SKILL.md` | 7 | CODE_FIX | Applied | TEMPLATE |
| T7368 | Protect cookie-authenticated routes with SameSite cookies and CSRF tokens (FastAPI) | `skills/api-security/T7368-protect-cookie-authenticated-routes-with-samesite-cookies/SKILL.md` | 7 | CODE_FIX | Applied | TEMPLATE |

### authentication

15 skill file(s).

| ID | Title | Skill File | Priority | Category | Status | Source |
| --- | --- | --- | --- | --- | --- | --- |
| T7354 | Hash user passwords with Argon2 or bcrypt via a vetted library (FastAPI) | `skills/authentication/T7354-hash-user-passwords-with-argon2-or-bcrypt-via-a-vetted-lib/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T2 | Secure the password reset mechanism | `skills/authentication/T2-python/SKILL.md` | 9 | CODE_FIX | Applied | LIBRARY:TA8478 |
| T20 | Generate unique session IDs and reset old IDs after authentication | `skills/authentication/T20-python/SKILL.md` | 9 | CODE_FIX | Applied | LIBRARY:TA9297 |
| T558 | Authenticate all other components before any network communication with them | `skills/authentication/T558-authenticate-all-other-components-before-any-network-commun/SKILL.md` | 9 | CODE_FIX | Applied | TEMPLATE |
| T1918 | Integrate with SSO | `skills/authentication/T1918-integrate-with-sso/SKILL.md` | 9 | INFRA | Documented | TEMPLATE |
| T1919 | Use JSON Web Token (JWT) securely | `skills/authentication/T1919-python/SKILL.md` | 9 | CODE_FIX | Applied | LIBRARY:TA9313 |
| T7353 | Authenticate requests with signed JWTs and explicitly pinned algorithms (FastAPI) | `skills/authentication/T7353-authenticate-requests-with-signed-jwts-and-explicitly-pinn/SKILL.md` | 9 | CODE_FIX | Applied | TEMPLATE |
| T69 | Strong password requirements for server-to-server system accounts | `skills/authentication/T69-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA8615 |
| T70 | Implement account lockout or authentication throttling for system accounts | `skills/authentication/T70-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA9493 |
| T281 | Follow best practices when handling access tokens (API tokens) | `skills/authentication/T281-follow-best-practices-when-handling-access-tokens-api-token/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T4439 | Prevent authentication attacks (Bash/Shell) | `skills/authentication/T4439-prevent-authentication-attacks-bash-shell/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T156 | Validate certificate and its chain of trust properly | `skills/authentication/T156-validate-certificate-and-its-chain-of-trust-properly/SKILL.md` | 7 | CODE_FIX | Applied | TEMPLATE |
| T284 | Generate secure access tokens (API tokens) | `skills/authentication/T284-generate-secure-access-tokens-api-tokens/SKILL.md` | 7 | CODE_FIX | Applied | TEMPLATE |
| T394 | Secure one-time passwords (OTP) | `skills/authentication/T394-python/SKILL.md` | 7 | CODE_FIX | Applied | LIBRARY:TA9351 |
| T1889 | Secure the configuration of the authorization server | `skills/authentication/T1889-secure-the-configuration-of-the-authorization-server/SKILL.md` | 7 | CODE_FIX | Applied | TEMPLATE |

### authorization

10 skill file(s).

| ID | Title | Skill File | Priority | Category | Status | Source |
| --- | --- | --- | --- | --- | --- | --- |
| T7355 | Enforce endpoint authorization with dependencies and OAuth2 scopes (FastAPI) | `skills/authorization/T7355-enforce-endpoint-authorization-with-dependencies-and-oauth/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T184 | Perform authorization checks on RESTful web services | `skills/authorization/T184-python/SKILL.md` | 9 | CODE_FIX | Applied | LIBRARY:TA9310 |
| T17 | Do not only rely on client-side authorization | `skills/authorization/T17-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA9296 |
| T19 | Restrict Application's Access to Database | `skills/authorization/T19-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA8571 |
| T50 | Use indirect object reference maps if accessing files | `skills/authorization/T50-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA9304 |
| T378 | Authorize every request for data objects | `skills/authorization/T378-authorize-every-request-for-data-objects/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T2598 | Implement query-level access control | `skills/authorization/T2598-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA9511 |
| T4440 | Enforce access controls (Bash/Shell) | `skills/authorization/T4440-enforce-access-controls-bash-shell/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T7356 | Enforce object-level ownership checks on every resource access (FastAPI) | `skills/authorization/T7356-enforce-object-level-ownership-checks-on-every-resource-ac/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T338 | Control access to resources through user authentication and authorization | `skills/authorization/T338-python/SKILL.md` | 7 | CODE_FIX | Applied | LIBRARY:TA9312 |

### crypto

7 skill file(s).

| ID | Title | Skill File | Priority | Category | Status | Source |
| --- | --- | --- | --- | --- | --- | --- |
| T1468 | Encrypt sensitive data at rest in the browser | `skills/crypto/T1468-encrypt-sensitive-data-at-rest-in-the-browser/SKILL.md` | 9 | INFRA | Documented | TEMPLATE |
| T21 | Ensure all data in transit is encrypted using a secure TLS channel | `skills/crypto/T21-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA8620 |
| T59 | Use standard libraries for cryptography | `skills/crypto/T59-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA8547 |
| T60 | Use correct and approved cryptographic algorithms, parameters, and key lengths | `skills/crypto/T60-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA9492 |
| T4443 | Prevent cryptographic failures (Bash/Shell) | `skills/crypto/T4443-prevent-cryptographic-failures-bash-shell/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T151 | Use cryptographically secure random numbers | `skills/crypto/T151-python/SKILL.md` | 7 | CODE_FIX | Applied | LIBRARY:TA9352 |
| T295 | Avoid storing unencrypted confidential data without access control mechanisms | `skills/crypto/T295-python/SKILL.md` | 7 | CODE_FIX | Applied | LIBRARY:TA9517 |

### data-protection

6 skill file(s).

| ID | Title | Skill File | Priority | Category | Status | Source |
| --- | --- | --- | --- | --- | --- | --- |
| T178 | Obtain consent from users prior to collecting personal information | `skills/data-protection/T178-obtain-consent-from-users-prior-to-collecting-personal-info/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T604 | Implement a consent withdrawal mechanism | `skills/data-protection/T604-implement-a-consent-withdrawal-mechanism/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T744 | Protect pseudonymized personal information | `skills/data-protection/T744-protect-pseudonymized-personal-information/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T754 | Enable the restriction of processing personal information of an individual for a specific purpose | `skills/data-protection/T754-enable-the-restriction-of-processing-personal-information-o/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T1539 | Clear browser data on user logout | `skills/data-protection/T1539-clear-browser-data-on-user-logout/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T742 | Implement technical measures to ensure the accuracy of personal information | `skills/data-protection/T742-implement-technical-measures-to-ensure-the-accuracy-of-pers/SKILL.md` | 7 | CODE_FIX | Applied | TEMPLATE |

### infrastructure

13 skill file(s).

| ID | Title | Skill File | Priority | Category | Status | Source |
| --- | --- | --- | --- | --- | --- | --- |
| T1917 | Perform container security assessment | `skills/infrastructure/T1917-perform-container-security-assessment/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T4746 | Ensure container images are secure | `skills/infrastructure/T4746-ensure-container-images-are-secure/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T4751 | Reduce the attack surface of container images | `skills/infrastructure/T4751-reduce-the-attack-surface-of-container-images/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T7362 | Enforce trusted hosts and HTTPS-only transport with Starlette middleware (FastAPI) | `skills/infrastructure/T7362-enforce-trusted-hosts-and-https-only-transport-with-starle/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T7379 | Serve static files only from a dedicated non-sensitive directory (FastAPI) | `skills/infrastructure/T7379-serve-static-files-only-from-a-dedicated-non-sensitive-dir/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T35 | Fine-tune HTTP server settings | `skills/infrastructure/T35-fine-tune-http-server-settings/SKILL.md` | 9 | CODE_FIX | Applied | TEMPLATE |
| T214 | Protect confidential files on operating system or server | `skills/infrastructure/T214-protect-confidential-files-on-operating-system-or-server/SKILL.md` | 9 | CODE_FIX | Applied | TEMPLATE |
| T7412 | Isolate dangerous functionality and risky third-party components using sandboxing or encapsulation | `skills/infrastructure/T7412-isolate-dangerous-functionality-and-risky-third-party-comp/SKILL.md` | 9 | CODE_FIX | Applied | TEMPLATE |
| T573 | Prevent UDDI/ebXML spoofing | `skills/infrastructure/T573-prevent-uddi-ebxml-spoofing/SKILL.md` | 8 | INFRA | Documented | TEMPLATE |
| T2256 | Authenticate and log all access to registries containing sensitive or proprietary images | `skills/infrastructure/T2256-authenticate-and-log-all-access-to-registries-containing-s/SKILL.md` | 8 | INFRA | Documented | TEMPLATE |
| T4441 | Prevent attacks related to environmental vulnerabilities (Bash/Shell) | `skills/infrastructure/T4441-prevent-attacks-related-to-environmental-vulnerabilities-b/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T4442 | Manage and protect script processes (Bash/Shell) | `skills/infrastructure/T4442-manage-and-protect-script-processes-bash-shell/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T374 | Offload HTTP request handling to dedicated modules | `skills/infrastructure/T374-offload-http-request-handling-to-dedicated-modules/SKILL.md` | 7 | INFRA | Applied | TEMPLATE |

### input-validation

22 skill file(s).

| ID | Title | Skill File | Priority | Category | Status | Source |
| --- | --- | --- | --- | --- | --- | --- |
| T38 | Bind variables in SQL statements | `skills/input-validation/T38-python/SKILL.md` | 10 | CODE_FIX | Applied | LIBRARY:TA9283 |
| T42 | Avoid relying on untrusted data for server-side selection | `skills/input-validation/T42-python/SKILL.md` | 10 | CODE_FIX | Applied | LIBRARY:TA9489 |
| T43 | Avoid unsafe operating system interaction | `skills/input-validation/T43-python/SKILL.md` | 10 | CODE_FIX | Applied | LIBRARY:TA9320 |
| T7357 | Drive request parsing with strict Pydantic models and forbid extra fields (FastAPI) | `skills/input-validation/T7357-drive-request-parsing-with-strict-pydantic-models-and-forb/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T7359 | Prevent SQL injection with ORM queries and parameterized raw SQL (FastAPI) | `skills/input-validation/T7359-prevent-sql-injection-with-orm-queries-and-parameterized-r/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T7360 | Block server-side request forgery in outbound and background-task calls (FastAPI) | `skills/input-validation/T7360-block-server-side-request-forgery-in-outbound-and-backgrou/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T7366 | Validate and safely store uploaded files (FastAPI) | `skills/input-validation/T7366-validate-and-safely-store-uploaded-files-fastapi/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T7380 | Avoid OS command and dynamic code execution on user input (FastAPI) | `skills/input-validation/T7380-avoid-os-command-and-dynamic-code-execution-on-user-input/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T7381 | Use safe parsers and never deserialize untrusted binary data (FastAPI) | `skills/input-validation/T7381-use-safe-parsers-and-never-deserialize-untrusted-binary-da/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T2599 | Protect against connection string parameter pollution | `skills/input-validation/T2599-protect-against-connection-string-parameter-pollution/SKILL.md` | 9 | CODE_FIX | Applied | TEMPLATE |
| T36 | Escape untrusted data in HTML, HTML attributes, CSS, and JavaScript | `skills/input-validation/T36-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA9293 |
| T1144 | Prevent Server-Side Template Injection (SSTI) | `skills/input-validation/T1144-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA9360 |
| T1365 | Mitigate Server Side Request Forgery | `skills/input-validation/T1365-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA8521 |
| T4434 | Prevent injection attacks (Bash/Shell) | `skills/input-validation/T4434-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA8524 |
| T4435 | Prevent path traversal and file path manipulation (Bash/Shell) | `skills/input-validation/T4435-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA8554 |
| T4436 | Protect directory writing and reading (Bash/Shell) | `skills/input-validation/T4436-protect-directory-writing-and-reading-bash-shell/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T4437 | Prevent input file attacks (Bash/Shell) | `skills/input-validation/T4437-prevent-input-file-attacks-bash-shell/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T4438 | Prevent file upload vulnerabilities (Bash/Shell) | `skills/input-validation/T4438-python/SKILL.md` | 8 | CODE_FIX | Applied | LIBRARY:TA8520 |
| T7377 | Escape and sanitize user content in server-rendered HTML (FastAPI) | `skills/input-validation/T7377-escape-and-sanitize-user-content-in-server-rendered-html-f/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T7378 | Restrict redirect targets to relative paths or an allowlist (FastAPI) | `skills/input-validation/T7378-restrict-redirect-targets-to-relative-paths-or-an-allowlis/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T4433 | Prevent path environment attacks (Bash/Shell) | `skills/input-validation/T4433-prevent-path-environment-attacks-bash-shell/SKILL.md` | 7 | CODE_FIX | Applied | TEMPLATE |
| T7411 | Implement controls for content intended to be displayed as text | `skills/input-validation/T7411-implement-controls-for-content-intended-to-be-displayed-as/SKILL.md` | 7 | INFRA | Applied | TEMPLATE |

### logging-monitoring

5 skill file(s).

| ID | Title | Skill File | Priority | Category | Status | Source |
| --- | --- | --- | --- | --- | --- | --- |
| T7371 | Emit structured audit logs without leaking sensitive data (FastAPI) | `skills/logging-monitoring/T7371-emit-structured-audit-logs-without-leaking-sensitive-data/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T2602 | Log typical database and server activities and related metadata | `skills/logging-monitoring/T2602-log-typical-database-and-server-activities-and-related-met/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T49 | Disable and remove debug capabilities and code/data, and prepare application for release | `skills/logging-monitoring/T49-python/SKILL.md` | 7 | CODE_FIX | Applied | LIBRARY:TA8625 |
| T349 | Protect audit information and logs against unauthorized access | `skills/logging-monitoring/T349-protect-audit-information-and-logs-against-unauthorized-acc/SKILL.md` | 7 | CODE_FIX | Applied | TEMPLATE |
| T7370 | Return generic errors and disable debug output in production (FastAPI) | `skills/logging-monitoring/T7370-return-generic-errors-and-disable-debug-output-in-producti/SKILL.md` | 7 | CODE_FIX | Applied | TEMPLATE |

### secrets-management

2 skill file(s).

| ID | Title | Skill File | Priority | Category | Status | Source |
| --- | --- | --- | --- | --- | --- | --- |
| T76 | Do not hardcode passwords | `skills/secrets-management/T76-python/SKILL.md` | 10 | CODE_FIX | Applied | LIBRARY:TA8509 |
| T7369 | Externalize the JWT signing key and other secrets from code (FastAPI) | `skills/secrets-management/T7369-externalize-the-jwt-signing-key-and-other-secrets-from-cod/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |

### supply-chain

11 skill file(s).

| ID | Title | Skill File | Priority | Category | Status | Source |
| --- | --- | --- | --- | --- | --- | --- |
| T186 | Use recommended settings and the latest patches for third party libraries and software | `skills/supply-chain/T186-python/SKILL.md` | 10 | CODE_FIX | Applied | LIBRARY:TA9369 |
| T7374 | Pin, hash, and continuously audit Python dependencies (FastAPI) | `skills/supply-chain/T7374-pin-hash-and-continuously-audit-python-dependencies-fastap/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |
| T3905 | Ensure pipeline efficiency and security (GitHub) | `skills/supply-chain/T3905-ensure-pipeline-efficiency-and-security-github/SKILL.md` | 8 | INFRA | Applied | TEMPLATE |
| T3906 | Implement secure build worker management (GitHub) | `skills/supply-chain/T3906-implement-secure-build-worker-management-github/SKILL.md` | 8 | INFRA | Applied | TEMPLATE |
| T3907 | Ensure pipeline definition and security (GitHub) | `skills/supply-chain/T3907-ensure-pipeline-definition-and-security-github/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T3908 | Enforce artifact signing (GitHub) | `skills/supply-chain/T3908-enforce-artifact-signing-github/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T3909 | Ensure third-party artifact security (GitHub) | `skills/supply-chain/T3909-ensure-third-party-artifact-security-github/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T3910 | Implement dependency management strategy (GitHub) | `skills/supply-chain/T3910-implement-dependency-management-strategy-github/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |
| T3912 | Enforce artifact certification and uploading rules (GitHub) | `skills/supply-chain/T3912-enforce-artifact-certification-and-uploading-rules-github/SKILL.md` | 8 | INFRA | Applied | TEMPLATE |
| T3913 | Implement package registry security (GitHub) | `skills/supply-chain/T3913-implement-package-registry-security-github/SKILL.md` | 8 | INFRA | Applied | TEMPLATE |
| T3914 | Implement artifact origin information policy (GitHub) | `skills/supply-chain/T3914-implement-artifact-origin-information-policy-github/SKILL.md` | 8 | CODE_FIX | Applied | TEMPLATE |

### testing

1 skill file(s).

| ID | Title | Skill File | Priority | Category | Status | Source |
| --- | --- | --- | --- | --- | --- | --- |
| T7376 | Add automated security regression tests for critical controls (FastAPI) | `skills/testing/T7376-add-automated-security-regression-tests-for-critical-contr/SKILL.md` | 10 | CODE_FIX | Applied | TEMPLATE |

## Completion Requirements

- Every one of the 108 skill files must reach a terminal status.
- Code countermeasures (CODE_FIX / ML_CODE) are complete when the fix is implemented and its Success Criteria verified; mark `**Status:** Applied`.
- Documentation-only countermeasures (ML_DOC / INFRA) are complete when the guidance is recorded; mark `**Status:** Documented`.
- 34 files carry SD Elements library guidance verbatim. Do not rewrite that text; implement it.
- 74 files are project-specific recipes naming the file and line to change.
- These library-sourced countermeasures also carry project Additional Requirements appended at the bottom of their skill file: T21, T49, T151, T338, T1362.
- PROCESS countermeasures are out of scope for code changes and are already noted in SD Elements.

## Progress Tracking

| Domain | Skill Files | Pending | Complete |
| --- | --- | --- | --- |
| api-security | 16 | 16 | 0 |
| authentication | 15 | 15 | 0 |
| authorization | 10 | 10 | 0 |
| crypto | 7 | 7 | 0 |
| data-protection | 6 | 6 | 0 |
| infrastructure | 13 | 13 | 0 |
| input-validation | 22 | 22 | 0 |
| logging-monitoring | 5 | 5 | 0 |
| secrets-management | 2 | 2 | 0 |
| supply-chain | 11 | 11 | 0 |
| testing | 1 | 1 | 0 |
| **Total** | **108** | **108** | **0** |

## Verification Checklist

- [ ] All 108 skill files reviewed
- [ ] Every code fix has a corresponding test or manual verification
- [ ] No secrets, tokens, or credentials introduced in any fix
- [ ] Full test suite passes after the fixes
- [ ] Each skill file's `**Status:**` line reflects its true state
- [ ] Results reported back to SD Elements

<!-- SDE-SECURITY-HARDENING-END -->
