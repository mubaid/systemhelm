# Pull request

## Summary

<!-- What this changes and why. Link related issues: Fixes #NNN. -->

## Checklist

- [ ] Backend: `SYSTEMHELM_ENV=test pytest backend/tests -q` passes
- [ ] Frontend: `npm run build` passes and `NODE_ENV=test npx vitest run` passes
- [ ] `bash -n` passes on any touched shell script
- [ ] No changes under `backend/app/static/` (build output only)
- [ ] Scope limited to this PR's purpose (no drive-by refactors)
