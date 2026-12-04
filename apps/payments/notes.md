# Business Rules for the Payments App

**NEVER EDIT THIS FILE BY HAND** - This file is hand-written and never overwritten by the generator.

## Register (`POST /api/register`)
- Writes 1 row to `users` table (find it by email).
- Email is stored in **LOWER CASE**.
- `fullName` -> `full_name` column.
- `password` -> `password_hash` column (bcrypt hash).
  - Only check: hash is not null and differs from the plain password.
- New users get `status = 1` (active).

## User Status Codes (`users.status`)
- `1` = active
- `2` = locked
- `3` = deleted

## Login (`POST /api/login`)
- Writes 1 row to `login_audit` for **EVERY** attempt (success true or false).
- A successful login **also** writes 1 row to `auth_tokens`.
- `login_audit.user_id` is NULL when the email does not exist in `users`.

## Error Responses
- Validation errors return **422** (not 400).
- Duplicate email returns **409**.
- Bad credentials return **401**.
- Missing/invalid token returns **401**.

## Test Data Rules
- **Always** use unique emails like: `autotest_<yyyymmddHHMMSS>@test.com`
- Valid password: `Test@1234` (meets min 8 chars, has upper, lower, digit, special)
- Invalid password example: `WrongPass1`

## Database Notes
- `users.password_hash`: bcrypt hash, never the plain password.
- `login_audit.success`: true = login succeeded, false = rejected.
- `auth_tokens.token`: Bearer token issued on successful login.
- Foreign keys:
  - `login_audit.user_id` -> `users.id`
  - `auth_tokens.user_id` -> `users.id`