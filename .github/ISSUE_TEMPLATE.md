# Issue report

## Type

- [ ] Bug report
- [ ] Feature request

## Description

<!-- For bugs: what happened, what you expected, and steps to reproduce.
     For features: what problem it solves and the proposed behavior. -->

## Environment (bugs)

- SystemHelm version (`cat /opt/systemhelm/.version`):
- Install method (quick-install / setup.sh / upgrade.sh):
- Browser (frontend issues):

## Reproduction (bugs)

1.
2.
3.

## Verification (maintainers)

- [ ] Reproduced on current `main`
- [ ] Backend: `SYSTEMHELM_ENV=test pytest backend/tests -q`
- [ ] Frontend: `npm run build` + `NODE_ENV=test npx vitest run`
