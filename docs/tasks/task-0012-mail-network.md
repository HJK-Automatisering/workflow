---
nummer: task-0012
titel: compose-lint: det eksterne netværk mail til mail-client
status: planlagt
kilde: interview
oprettet: 2026-12-01
---

# task-0012 — compose-lint: det eksterne netværk mail til mail-client

## Hvad og hvorfor
mail-clients API deles nu over netværket `mail`, der er oprettet på værten uden
for en stak og er Public i Portainer. Stakke, der bruger mail-client, skal på
`mail` i stedet for `mail-client_default`. Det gamle netværk arver
mail-client-stakkens adgang i Portainer, så mail-client ikke kan låses til
administratorer uden at lukke andre teams ude.

`proxy` er til at nå proxyen, og `mail` er til at nå mail-client.

## Færdig når
- [ ] `eksternt-netvaerk` godkender et netværk med `external: true`, når det er `proxy` eller `mail`, og afviser alle andre.
- [ ] `mail-client_default` behandles som proxyens gamle navn: én fejl på `eksternt-netvaerk` pr. linje, hvor det står (nøglen på topniveau, `name:` eller `external.name`, og hver services henvisning). Hver fejl har linjenummeret og siger, at det rettes til `mail`. Det kan ikke undtages.
- [ ] `nginx-proxy-manager_default` afvises som i `v1.8.0`.
- [ ] `alias` gælder stadig kun `proxy`.
- [ ] Et godt eksempel i `tests/compose/ok/` bruger `mail` og består. Et eksempel med `mail-client_default` og en undtagelse for det dækkes af selvtesten, på samme måde som proxyens gamle navn. Selvtesten er grøn.
- [ ] README: regeltabellen nævner begge tilladte netværk og siger, at `mail` kun er til stakke, der kalder mail-client. Punktet under *Undtagelser* nævner begge gamle navne.
- [ ] Scriptet er kørt mod de lokale kloner af app-repoer. Noten siger, hvor mange der fejler på `mail-client_default`, men ikke hvilke.
- [ ] Lint er grøn i GitHub.

## Hvad vi ikke rører
- De øvrige regler.
- Workflow-dokumentet og dets eksempel i agenter-repoet. Det rettes dér, efter udgivelsen.
- mail-clients egen compose-fil. `mail-client_default` er dens eget netværk og er ikke eksternt dér.

## Afhænger af
task-0013. Selvtesten skal ligge i `scripts/validate.py`.

## Beslutninger
- BESLUTTET: To tilladte eksterne netværk, `proxy` og `mail`. Svar fra mennesket 2026-12-01, som fastholder bestillingen mod `docker-host`s beslutning samme dag om at nå mail-client over `proxy`.
- BESLUTTET: `mail-client_default` kan ikke undtages. Svar fra mennesket 2026-12-01: kun menneskets egne stakke bruger det, og de rettes i dag.
- BESLUTTET: Udgives på `v1` som en bevidst undtagelse, sammen med task-0013 og task-0014.

## Åbne punkter
intet

## Indvendinger

## Developers noter
<Alt over denne overskrift ejes af architect. Alt under skrives kun af developer.>
