"""Lint en compose-fil mod reglerne i deploy-kontrakten.

Bruges af .github/workflows/compose-lint.yaml (pull requests) og af
deploy-update.yaml (efter opdateringen af image-feltet, foer commit paa main),
og kan koeres lokalt uden GitHub-kontekst:

    .venv\\Scripts\\python.exe scripts\\compose_lint.py deploy\\docker-compose.yml

Exit-koder:

    0  ingen fejl; advarsler er tilladt
    1  mindst én fejl
    2  forkerte argumenter (argparse)

Raekkefoelge:

    1. Filen laeses som YAML. Kan den ikke det, er det én fejl, og resten
       springes over - reglerne kan ikke tjekkes paa noget der ikke parser.
    2. `docker compose -f <fil> config -q --no-interpolate`. --no-interpolate,
       saa tjekket ikke afhaenger af hvilke variabler der er sat paa den
       maskine der koerer, og ingen stack.env behoeves. Findes docker compose
       ikke (typisk lokalt), springes trinnet over med en advarsel; den fulde
       kontrol sker i GitHub Actions.
    3. Reglerne, pr. service - og for netvaerk paa topniveau. En service
       skal selv vaelge sit netvaerk (`implicit-netvaerk`), saa stacken aldrig
       opretter et `default`-netvaerk som ingen har bedt om. Kontaktpersonen
       (`kontakt`) tjekkes for stacken som helhed.
    4. Undtagelser i topniveau-feltet `x-undtagelser`.

Hver fejl og advarsel skrives paa stderr i det format GitHub Actions viser
som annotation paa filen:

    ::error file=<fil>,line=<n>::[<regel>] <service>: <besked>
    ::warning file=<fil>,line=<n>::[<regel>] <service>: <besked>

Regelnavnet i de kantede parenteser er det samme som i README og i
agenternes deploy-kontrakt, saa fejlen kan rettes uden at laese scriptet.
Fund der ikke hoerer til en regel, bruger `[yaml]`, `[compose]`, `[struktur]`
og `[undtagelse]`.

Undtagelser:

    x-undtagelser:
      - service: web
        regel: bind-mount
        begrundelse: "Leverandoerens image kraever en konfigurationsfil paa denne sti"
        godkendt-af: "Navn Navnesen"
        dato: "2026-10-01"

En gyldig undtagelse goer fejlene for den regel paa den service til
advarsler. Manglende `service`, `godkendt-af` eller `dato`, eller et ukendt
regelnavn, er selv en fejl, og undtagelsen daekker saa intet. En dato aeldre
end et aar giver en advarsel; en undtagelse der ikke rammer nogen fejl, er
doed og giver ogsaa en advarsel. For reglerne `eksternt-netvaerk` og
`unoedigt-netvaerk` er `service` netvaerkets navn, fordi reglen gaelder et
netvaerk og ikke en service. For `kontakt` daekker en undtagelse paa en
hvilken som helst service i filen ogsaa fundet for en stack helt uden
kontaktperson, fordi én label daekker hele stacken. Andre fund
uden service - en committet .env eller stack.env i compose-filens mappe -
kan ikke undtages.

Hvorfor ruamel.yaml: den kender linjen for hver noegle og hvert listeelement,
saa fejlen kan pege paa den linje der skal rettes. pyyaml kan ikke det.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.constructor import DuplicateKeyError
from ruamel.yaml.error import YAMLError

EXIT_OK = 0
EXIT_ERROR = 1

# Regelnavnene deles med README og agenternes deploy-kontrakt. Omdoebes et,
# skal det rettes begge steder - og i tests/compose/fejl/<regel>.yml.
REGLER = (
    'build', 'latest', 'privileged', 'docker-sock', 'bind-mount', 'host-adgang',
    'hemmelighed', 'env-vaerdi', 'env-fil', 'restart', 'mem-limit', 'logging',
    'ports', 'container-name', 'eksternt-netvaerk', 'alias', 'unoedigt-netvaerk',
    'implicit-netvaerk', 'kontakt',
)

# De eneste eksterne netvaerk. Begge er oprettet direkte paa vaerten uden en
# stak og er Public i Portainer, saa alle teams kan bruge dem. `proxy` er til
# at naa proxyen, `mail` til at naa mail-client.
PROXY_NETVAERK = 'proxy'
MAIL_NETVAERK = 'mail'
TILLADTE_EKSTERNE = (PROXY_NETVAERK, MAIL_NETVAERK)
# De netvaerk de afloeser. De blev oprettet af proxyens og mail-clients
# stakke, og Portainer regner et netvaerk for en del af den stak, der
# oprettede det: stakken kunne ikke laases til administratorer uden at lukke
# de andre stakke ude. Navnene kan ikke undtages - en stak paa et af dem
# mister forbindelsen, naar netvaerket lukkes eller stakken laases, med en
# groen udrulning.
GAMLE_NETVAERK = {
    'nginx-proxy-manager_default': PROXY_NETVAERK,
    'mail-client_default': MAIL_NETVAERK,
}
# docker-monitor laeser labelen og sender stackens kontaktperson sine mails.
# Vaerdien er altid stackens variabel; en adresse hoerer aldrig i repoet.
KONTAKT_LABEL = 'hjk.kontakt'
KONTAKT_VAERDI = '${CONTACT_EMAIL}'
DOCKER_SOCK = '/var/run/docker.sock'
FLYTBARE_TAGS = ('latest', 'main', 'master', 'stable', 'edge', 'dev', 'nightly', 'lts')
HOST_ADGANG_NOEGLER = ('devices', 'cap_add', 'sysctls', 'security_opt')
HEMMELIG_DELSTRENG = ('PASSWORD', 'PASSWD', 'SECRET', 'TOKEN', 'CREDENTIALS')
HEMMELIG_LED = ('KEY', 'PRIVATE')
ENV_FILNAVNE = ('stack.env', '.env')
UNDTAGELSE_MAKS_ALDER = timedelta(days=365)

# Praecis `${NAVN}` og intet andet. `${NAVN:-x}`, `${NAVN-x}`, `$NAVN` og
# `tekst${NAVN}` falder igennem, saa en vaerdi aldrig kan gemme sig i en
# standardvaerdi.
SUBSTITUTION = re.compile(r'^\$\{[A-Za-z_][A-Za-z0-9_]*\}$')


@dataclass
class Fund:
    regel: str
    emne: str | None   # service eller netvaerk; None for fund paa filniveau
    line: int | None   # 1-baseret; None hvis der ikke er en linje at pege paa
    besked: str
    advarsel: bool = False
    kan_undtages: bool = True


def key_line(mapping, key, fallback: int | None = None) -> int | None:
    """1-baseret linje for noeglen `key` i en ruamel-mapping."""
    try:
        return mapping.lc.key(key)[0] + 1
    except (KeyError, AttributeError, TypeError):
        return fallback


def item_line(seq, index: int, fallback: int | None = None) -> int | None:
    """1-baseret linje for element nr. `index` i en ruamel-liste."""
    try:
        return seq.lc.item(index)[0] + 1
    except (KeyError, AttributeError, TypeError, IndexError):
        return fallback


def er_sand(v) -> bool:
    """`true` som YAML-boolean eller som tekst. ruamel laeser YAML 1.2, hvor
    `yes` er en streng - compose selv godtager den, saa det goer vi ogsaa."""
    return v is True or (isinstance(v, str) and v.strip().lower() in ('true', 'yes', 'on'))


def er_substitution(v) -> bool:
    return isinstance(v, str) and SUBSTITUTION.match(v) is not None


def ligner_hemmelighed(noegle: str) -> bool:
    k = noegle.upper()
    if any(s in k for s in HEMMELIG_DELSTRENG):
        return True
    return any(led in HEMMELIG_LED for led in k.split('_'))


def image_tag(ref: str) -> str | None:
    """Tagget i en image-reference, eller None hvis der ikke er et.

    `host:5000/org/app:1.2@sha256:...` -> `1.2`. Kun sidste sti-led kan have
    et tag, saa et kolon i registry-porten taeller ikke.
    """
    ref = ref.split('@', 1)[0]
    sidste = ref.rpartition('/')[2]
    if ':' not in sidste:
        return None
    return sidste.rsplit(':', 1)[1]


def volume_kilde(item) -> tuple[str | None, str | None]:
    """(kilde, type) for et volume i kort eller lang form.

    Kort form `kilde:maal[:tilstand]` giver kilden; `- /data` alene er et
    anonymt volume paa en sti i containeren og har ingen kilde. Lang form
    giver `source` og `type`.
    """
    if isinstance(item, str):
        dele = item.split(':')
        if len(dele) >= 2:
            return dele[0], None
        return None, None
    if isinstance(item, dict):
        kilde = item.get('source')
        typ = item.get('type')
        return (str(kilde) if kilde is not None else None,
                str(typ) if typ is not None else None)
    return None, None


def er_vaertssti(kilde: str) -> bool:
    return kilde.startswith(('/', './', '../'))


def env_poster(env):
    """-> [(noegle, vaerdi eller None, indeks eller None)] for begge former.

    Mapping-form: `NOEGLE: ${NOEGLE}`. Listeform: `- NOEGLE=${NOEGLE}`.
    Indekset er til linjeopslag i listeform; None i mapping-form.
    """
    poster = []
    if isinstance(env, dict):
        for k, v in env.items():
            poster.append((str(k), v, None))
    elif isinstance(env, list):
        for i, item in enumerate(env):
            if not isinstance(item, str):
                poster.append((str(item), None, i))
                continue
            k, sep, v = item.partition('=')
            poster.append((k, v if sep else None, i))
    return poster


def lint_service(navn: str, svc, svc_line: int | None) -> list[Fund]:
    fund: list[Fund] = []

    def fejl(regel: str, besked: str, line: int | None = None) -> None:
        fund.append(Fund(regel, navn, line if line is not None else svc_line, besked))

    # build
    if 'build' in svc:
        fejl('build', 'har `build:`. Imaget bygges og signeres af docker-publish.yaml og '
                      'udrulles som et versionstag - compose-filen peger kun paa et image.',
             key_line(svc, 'build'))

    # latest
    image = svc.get('image')
    if not isinstance(image, str) or not image.strip():
        fejl('latest', 'har intet `image:`-felt. Skriv imaget med et versionstag, fx '
                       '`image: ghcr.io/<org>/<app>:1.2.3`.', key_line(svc, 'image'))
    else:
        tag = image_tag(image)
        line = key_line(svc, 'image')
        if tag is None:
            fejl('latest', f'imaget `{image}` har intet tag og peger dermed paa `latest`, som '
                           f'flytter sig. Skriv et versionstag, fx `:1.2.3`.', line)
        elif tag.lower() in FLYTBARE_TAGS:
            fejl('latest', f'imaget `{image}` har tagget `{tag}`, som flytter sig. Skriv et '
                           f'versionstag, fx `:1.2.3`.', line)
        elif not any(c.isdigit() for c in tag):
            fejl('latest', f'imaget `{image}` har tagget `{tag}` uden et ciffer, saa det kan ikke '
                           f'vaere en version. Skriv et versionstag, fx `:1.2.3`.', line)

    # privileged
    if er_sand(svc.get('privileged')):
        fejl('privileged', 'koerer med `privileged: true`, som giver containeren fuld adgang til '
                           'vaerten. Fjern det.', key_line(svc, 'privileged'))

    # docker-sock og bind-mount. Docker-socketen er ogsaa en bind-mount, men
    # ét volume skal give én fejl, og docker-sock er den praecise.
    volumes = svc.get('volumes')
    if isinstance(volumes, list):
        for i, item in enumerate(volumes):
            line = item_line(volumes, i, svc_line)
            kilde, typ = volume_kilde(item)
            if kilde is not None and kilde.rstrip('/') == DOCKER_SOCK:
                fejl('docker-sock', f'monterer `{DOCKER_SOCK}`, som giver containeren kontrol '
                                    f'over alle containere paa vaerten. Fjern det.', line)
            elif typ == 'bind' or (kilde is not None and er_vaertssti(kilde)):
                fejl('bind-mount', f'monterer stien `{kilde}` fra vaerten. Brug et navngivet '
                                   f'volume, der staar under `volumes:` paa topniveau.', line)

    # host-adgang
    if isinstance(svc.get('network_mode'), str) and svc['network_mode'].strip() == 'host':
        fejl('host-adgang', 'har `network_mode: host`. Al adgang gaar via proxy-netvaerket; '
                            'fjern det.', key_line(svc, 'network_mode'))
    if isinstance(svc.get('pid'), str) and svc['pid'].strip() == 'host':
        fejl('host-adgang', 'har `pid: host`, som giver indsigt i vaertens processer. Fjern det.',
             key_line(svc, 'pid'))
    for noegle in HOST_ADGANG_NOEGLER:
        if noegle in svc:
            fejl('host-adgang', f'har `{noegle}:`, som giver adgang til vaerten ud over det '
                                f'normale. Fjern det, eller skriv en undtagelse.', key_line(svc, noegle))

    # hemmelighed og env-vaerdi: én fejl pr. noegle, hemmelighed vinder.
    env = svc.get('environment')
    for noegle, vaerdi, indeks in env_poster(env):
        if er_substitution(vaerdi):
            continue
        line = item_line(env, indeks, svc_line) if indeks is not None else key_line(env, noegle, svc_line)
        if ligner_hemmelighed(noegle):
            fejl('hemmelighed',
                 f'`{noegle}` ligner en hemmelighed, og vaerdien er ikke praecis `${{NAVN}}`. '
                 f'Skriv `{noegle}=${{{noegle}}}` og saet vaerdien som stackens variabel i '
                 f'Portainer. Standardvaerdier som `${{NAVN:-x}}` er heller ikke tilladt.', line)
        elif vaerdi is None:
            fejl('env-vaerdi',
                 f'`{noegle}` staar uden vaerdi. Skriv `{noegle}=${{{noegle}}}` og saet vaerdien '
                 f'som stackens variabel i Portainer.', line)
        else:
            fejl('env-vaerdi',
                 f'`{noegle}` har en vaerdi skrevet i filen; kun praecis `${{NAVN}}` er tilladt. '
                 f'Skriv `{noegle}=${{{noegle}}}` og saet vaerdien som stackens variabel i '
                 f'Portainer. Standardvaerdier som `${{NAVN:-x}}` er heller ikke tilladt.', line)

    # env-fil (servicedelen; den committede fil tjekkes paa filniveau)
    if 'env_file' in svc:
        fejl('env-fil', 'har `env_file:`. Portainer skriver ingen stack.env for Git-stacks; '
                        'variablerne saettes paa stacken og substitueres ind, hvor der staar '
                        '`${NAVN}`. Fjern `env_file`.', key_line(svc, 'env_file'))

    # restart
    if 'restart' not in svc or svc.get('restart') is None:
        fejl('restart', 'mangler `restart`. Skriv `restart: unless-stopped`, saa containeren kommer '
                        'op igen efter genstart af vaerten.', key_line(svc, 'restart'))
    else:
        r = svc['restart']
        if r is False or (isinstance(r, str) and r.strip().lower() == 'no'):
            fejl('restart', 'har `restart: no`. Skriv `restart: unless-stopped`, saa containeren '
                            'kommer op igen efter genstart af vaerten.', key_line(svc, 'restart'))

    # mem-limit
    har_mem_limit = svc.get('mem_limit') not in (None, '')
    deploy = svc.get('deploy')
    resources = deploy.get('resources') if isinstance(deploy, dict) else None
    limits = resources.get('limits') if isinstance(resources, dict) else None
    har_deploy_limit = isinstance(limits, dict) and limits.get('memory') not in (None, '')
    if not har_mem_limit and not har_deploy_limit:
        fejl('mem-limit', 'mangler en hukommelsesgraense. Skriv `mem_limit: 512m` (eller '
                          '`deploy.resources.limits.memory`), saa en enkelt container ikke kan '
                          'tage hele vaerten.')

    # logging
    logging = svc.get('logging')
    options = logging.get('options') if isinstance(logging, dict) else None
    mangler = [k for k in ('max-size', 'max-file')
               if not (isinstance(options, dict) and options.get(k) not in (None, ''))]
    if mangler:
        line = (key_line(logging, 'options') if isinstance(logging, dict) and 'options' in logging
                else key_line(svc, 'logging'))
        fejl('logging', f'mangler `logging.options.{"` og `logging.options.".join(mangler)}`. Uden '
                        f'dem vokser containerloggen, til disken er fuld. Skriv fx '
                        f'`max-size: "10m"` og `max-file: "3"`.', line)

    # ports
    if 'ports' in svc:
        fejl('ports', 'har `ports:`. Al adgang gaar via Nginx Proxy Manager paa proxy-netvaerket; '
                      'fjern `ports` og saet et alias under `networks`.', key_line(svc, 'ports'))

    # container-name
    if 'container_name' in svc:
        fejl('container-name', 'har `container_name:`, som kolliderer paa tvaers af stacks. Fjern '
                               'det; Docker navngiver containeren efter stack og service.',
             key_line(svc, 'container_name'))

    # implicit-netvaerk. Uden `networks:` og `network_mode` saetter compose
    # servicen paa stackens `default`, og saa opretter stacken et netvaerk som
    # ingen har valgt. Hvert netvaerk optager et af vaertens omkring 31
    # adresseomraader, og to services paa `default` er ikke bevis for at de
    # taler sammen - en worker og en scheduler der kun taler ud, goer ikke.
    # Et tomt `networks:` taeller som intet valg.
    if 'network_mode' not in svc and not svc.get('networks'):
        fejl('implicit-netvaerk',
             'har hverken `networks:` eller `network_mode`, saa den lander paa stackens '
             '`default`-netvaerk uden at nogen har valgt det. Vaelg netvaerket: '
             '`network_mode: bridge` hvis servicen kun taler ud, ellers skriv de netvaerk den '
             'skal tale med andre services paa under `networks:`.',
             key_line(svc, 'networks'))

    # eksternt-netvaerk: en henvisning til et af de gamle netvaerk. Hver linje
    # faar sit eget fund, saa beskeden kan sige praecis hvad der skal rettes.
    # Aliaset tjekkes ikke paa det gamle navn; én fejl pr. aarsag.
    nets = svc.get('networks')
    if isinstance(nets, list):
        gamle = [(str(n), item_line(nets, i, svc_line)) for i, n in enumerate(nets)
                 if str(n) in GAMLE_NETVAERK]
    elif isinstance(nets, dict):
        gamle = [(str(n), key_line(nets, n, svc_line)) for n in nets
                 if str(n) in GAMLE_NETVAERK]
    else:
        gamle = []
    for gammel, line in gamle:
        ny = GAMLE_NETVAERK[gammel]
        fund.append(Fund('eksternt-netvaerk', navn, line,
                         f'henviser til `{gammel}`, som er erstattet af `{ny}`. Ret `{gammel}` '
                         f'til `{ny}` paa denne linje. Det gamle navn kan ikke undtages.',
                         kan_undtages=False))

    # alias
    if isinstance(nets, list):
        for i, net in enumerate(nets):
            if net == PROXY_NETVAERK:
                fejl('alias', f'er paa `{PROXY_NETVAERK}` uden alias. Skriv netvaerket i mapping-form '
                              f'med `aliases:`, saa proxyen kan finde servicen paa et fast navn.',
                     item_line(nets, i, svc_line))
    elif isinstance(nets, dict) and PROXY_NETVAERK in nets:
        spec = nets.get(PROXY_NETVAERK)
        aliases = spec.get('aliases') if isinstance(spec, dict) else None
        if not aliases:
            fejl('alias', f'er paa `{PROXY_NETVAERK}` uden alias. Skriv `aliases:` med mindst et '
                          f'navn, saa proxyen kan finde servicen paa et fast navn.',
                 key_line(nets, PROXY_NETVAERK))

    return fund


def lint_netvaerk(doc) -> list[Fund]:
    fund: list[Fund] = []
    netvaerk = doc.get('networks')
    if not isinstance(netvaerk, dict):
        return fund
    for navn, spec in netvaerk.items():
        # Et gammelt navn som noegle, uanset hvad der staar under den.
        if str(navn) in GAMLE_NETVAERK:
            gammel, ny = str(navn), GAMLE_NETVAERK[str(navn)]
            fund.append(Fund('eksternt-netvaerk', gammel, key_line(netvaerk, navn),
                             f'netvaerket `{gammel}` er erstattet af `{ny}`. Ret `{gammel}:` til '
                             f'`{ny}:` paa denne linje, og ret ogsaa servicernes henvisninger. '
                             f'Det gamle navn kan ikke undtages.',
                             kan_undtages=False))
            continue
        if not isinstance(spec, dict):
            continue
        external = spec.get('external')
        # Et gammelt navn kan ogsaa gemme sig i `name:` - ogsaa under en noegle,
        # der hedder `proxy` eller `mail`. `external: {name: x}` er den gamle form.
        for kilde in (spec, external):
            if isinstance(kilde, dict) and str(kilde.get('name')) in GAMLE_NETVAERK:
                gammel = str(kilde.get('name'))
                ny = GAMLE_NETVAERK[gammel]
                fund.append(Fund('eksternt-netvaerk', str(navn),
                                 key_line(kilde, 'name', key_line(netvaerk, navn)),
                                 f'peger paa `{gammel}` med `name:`, som er erstattet af `{ny}`. '
                                 f'Skriv netvaerket som `{ny}:` med `external: true` og fjern '
                                 f'`name:` paa denne linje. Det gamle navn kan ikke undtages.',
                                 kan_undtages=False))
                break
        else:
            # `external: {name: x}` er den gamle form; den taeller ogsaa som ekstern.
            if (er_sand(external) or isinstance(external, dict)) and str(navn) not in TILLADTE_EKSTERNE:
                fund.append(Fund('eksternt-netvaerk', str(navn), key_line(netvaerk, navn),
                                 f'er et eksternt netvaerk. Kun `{PROXY_NETVAERK}` (til proxyen) og '
                                 f'`{MAIL_NETVAERK}` (til mail-client) maa vaere eksterne; alle '
                                 f'andre netvaerk hoerer til stacken selv.'))
    return fund


def lint_netvaerk_brug(services: dict, doc) -> list[Fund]:
    """Et netvaerk stacken selv opretter, med kun én service paa.

    Hvert netvaerk optager et adresseomraade paa vaerten, og Dockers
    standardpuljer giver kun plads til omkring 31. Et netvaerk med én service
    paa forbinder ingenting - det er bare et omraade der er brugt op. Compose
    opretter `default` saa snart én service staar paa det, og det goer den
    ogsaa uden at det er skrevet: en service uden `networks:` og uden
    `network_mode` staar paa `default`. Den taelles med, saa den holder
    `default` i live for andre services, men staar den alene, er fejlen
    `implicit-netvaerk`s og ikke denne regels. Eksterne netvaerk oprettes
    ikke af stacken og taelles ikke.
    """
    top = doc.get('networks') if isinstance(doc.get('networks'), dict) else {}

    def eksternt(navn: str) -> bool:
        spec = top.get(navn)
        if not isinstance(spec, dict):
            return False
        external = spec.get('external')
        return er_sand(external) or isinstance(external, dict)

    # netvaerk -> [(service, linje, servicens andre netvaerk, implicit)]
    brug: dict[str, list[tuple[str, int | None, list[str], bool]]] = {}
    for navn, svc in services.items():
        if not isinstance(svc, dict) or 'network_mode' in svc:
            continue
        svc_line = key_line(services, navn)
        nets = svc.get('networks')
        implicit = not nets
        if implicit:
            paa = [('default', svc_line)]
        elif isinstance(nets, list):
            paa = [(str(n), item_line(nets, i, svc_line)) for i, n in enumerate(nets)]
        elif isinstance(nets, dict):
            paa = [(str(n), key_line(nets, n, svc_line)) for n in nets]
        else:
            continue
        for net, line in paa:
            andre = [n for n, _ in paa if n != net]
            brug.setdefault(net, []).append((str(navn), line, andre, implicit))

    fund: list[Fund] = []
    for net, medlemmer in brug.items():
        if len(medlemmer) != 1 or eksternt(net):
            continue
        service, line, andre, implicit = medlemmer[0]
        # Staar servicen paa `default` uden at have valgt det, har
        # `implicit-netvaerk` allerede sagt det. Én fejl pr. aarsag.
        if implicit:
            continue
        if andre:
            raad = (f'Fjern `{net}` fra servicen; den staar allerede paa '
                    f'{", ".join(f"`{n}`" for n in andre)}.')
        else:
            raad = ('Saet `network_mode: bridge`, saa servicen bruger vaertens faelles netvaerk '
                    'i stedet for at faa sit eget.')
        fund.append(Fund('unoedigt-netvaerk', net, line,
                         f'kun servicen `{service}` er paa netvaerket, saa det forbinder ingenting '
                         f'og optager et af vaertens faa adresseomraader. {raad}'))
    return fund


def lint_kontakt(services: dict, doc) -> list[Fund]:
    """Stackens kontaktperson: labelen `hjk.kontakt` med praecis
    `${CONTACT_EMAIL}` paa mindst én service.

    Én service med labelen daekker hele stacken, fordi docker-monitor laeser
    kontaktpersonen pr. stack. Derfor er en manglende label et fund paa
    stacken (emne None) og ikke paa hver service. En label med en anden
    vaerdi - en fast adresse, en anden variabel, en standardvaerdi - er et
    fund paa den service, der baerer den. Har en service labelen med forkert
    vaerdi, siger det fund allerede hvad der skal rettes, og stacken faar
    ikke ogsaa et fund for at mangle den. Én fejl pr. aarsag.

    Kun `labels:` paa servicen taeller. `deploy.labels` saettes paa
    swarm-servicen og ses ikke paa containeren, som docker-monitor laeser.
    """
    fund: list[Fund] = []
    har_label = False
    for navn, svc in services.items():
        if not isinstance(svc, dict):
            continue
        labels = svc.get('labels')
        # Labels har samme to former som environment: mapping og `- noegle=vaerdi`.
        for noegle, vaerdi, indeks in env_poster(labels):
            if noegle.strip() != KONTAKT_LABEL:
                continue
            har_label = True
            if vaerdi == KONTAKT_VAERDI:
                continue
            line = (item_line(labels, indeks, key_line(services, navn)) if indeks is not None
                    else key_line(labels, noegle, key_line(services, navn)))
            fund.append(Fund('kontakt', str(navn), line,
                             f'labelen `{KONTAKT_LABEL}` skal have vaerdien praecis '
                             f'`{KONTAKT_VAERDI}`. Skriv `{KONTAKT_LABEL}: "{KONTAKT_VAERDI}"` og '
                             f'saet adressen som stackens variabel `CONTACT_EMAIL` i Portainer - '
                             f'aldrig i filen.'))
    if not har_label:
        fund.append(Fund('kontakt', None, key_line(doc, 'services', 1),
                         f'ingen service har labelen `{KONTAKT_LABEL}`, saa stacken har ingen '
                         f'kontaktperson og faar ingen mail fra docker-monitor. Skriv '
                         f'`{KONTAKT_LABEL}: "{KONTAKT_VAERDI}"` under `labels:` paa en service, '
                         f'og saet adressen som stackens variabel `CONTACT_EMAIL` i Portainer. '
                         f'En enkelt service daekker hele stacken.'))
    return fund


def lint_env_filer(path: Path) -> list[Fund]:
    """Tjek med `git ls-files`, om en stack.env eller .env er committet i
    compose-filens egen mappe. Kun den mappe: docker compose laeser alene en
    .env fra projektmappen, saa en committet .env andre steder i repoet (fx
    roden, som nogle upstream-projekter kraever) er usynlig for stacken.
    Filsystemet duer ikke: en lokal .env ligger der med vilje og er ignoreret
    af git."""
    git = shutil.which('git')
    if git is None:
        return [Fund('env-fil', None, None, 'git findes ikke paa denne maskine; tjekket for en '
                                               'committet stack.env eller .env er sprunget over.',
                     advarsel=True)]
    # Git siger selv, hvor compose-filens mappe ligger i repoet. Stien opløses
    # ikke foerst: gaar den gennem et symlink eller en junction, kan den opløste
    # sti ligge uden for repo-roden, saa en sammenligning af stier gaar galt.
    mappe = str(path.absolute().parent)
    try:
        top = subprocess.run([git, '-C', mappe, 'rev-parse', '--show-toplevel', '--show-prefix'],
                             capture_output=True, text=True, encoding='utf-8', errors='replace',
                             timeout=30)
        if top.returncode != 0:
            return [Fund('env-fil', None, None, 'compose-filen ligger ikke i et git-repo; tjekket '
                                                   'for en committet stack.env eller .env er '
                                                   'sprunget over.', advarsel=True)]
        # To linjer: repo-roden og compose-filens mappe relativt til den, med /
        # som skilletegn og / til sidst. Ligger filen i selve roden, er den
        # anden linje tom.
        linjer = top.stdout.split('\n')
        rod = linjer[0].strip()
        compose_mappe = linjer[1].strip().rstrip('/') if len(linjer) > 1 else ''
        if not rod:
            return [Fund('env-fil', None, None, 'git kunne ikke sige, hvor compose-filen ligger i '
                                                   'repoet; tjekket for en committet stack.env eller '
                                                   '.env er sprunget over.', advarsel=True)]
        r = subprocess.run([git, '-C', rod, 'ls-files', '-z'],
                           capture_output=True, text=True, encoding='utf-8', errors='replace',
                           timeout=30)
    except subprocess.TimeoutExpired:
        return [Fund('env-fil', None, None, 'git svarede ikke; tjekket for en committet stack.env '
                                               'eller .env er sprunget over.', advarsel=True)]
    if r.returncode != 0:
        return [Fund('env-fil', None, None, f'`git ls-files` fejlede ({r.stderr.strip()[:200]}); '
                                               f'tjekket for en committet stack.env eller .env er '
                                               f'sprunget over.', advarsel=True)]
    fund = []
    for sti in r.stdout.split('\0'):
        if not sti:
            continue
        mappe, _, navn = sti.rpartition('/')
        if navn in ENV_FILNAVNE and mappe == compose_mappe:
            fund.append(Fund('env-fil', None, None,
                             f'`{sti}` er committet i compose-filens mappe og laeses derfor af '
                             f'stacken naar den koerer. Variabler og hemmeligheder saettes paa '
                             f'stacken i Portainer og hoerer aldrig her. Fjern filen fra git '
                             f'(`git rm --cached`) og sikr at .gitignore daekker den.'))
    return fund


def compose_tjek(path: Path) -> Fund | None:
    """`docker compose config -q --no-interpolate`. None hvis filen er i orden."""
    docker = shutil.which('docker')
    if docker is None:
        return Fund('compose', None, None, 'docker findes ikke paa denne maskine; compose-tjekket er '
                                               'sprunget over. Det koerer i GitHub Actions.', advarsel=True)
    try:
        version = subprocess.run([docker, 'compose', 'version'], capture_output=True, text=True,
                                 encoding='utf-8', errors='replace', timeout=60)
        if version.returncode != 0:
            return Fund('compose', None, None, 'docker compose findes ikke paa denne maskine; '
                                                   'compose-tjekket er sprunget over. Det koerer i '
                                                   'GitHub Actions.', advarsel=True)
        r = subprocess.run([docker, 'compose', '-f', str(path), 'config', '-q', '--no-interpolate'],
                           capture_output=True, text=True, encoding='utf-8', errors='replace',
                           timeout=120)
    except subprocess.TimeoutExpired:
        return Fund('compose', None, None, 'docker compose svarede ikke inden for tidsgraensen. '
                                               'Koer tjekket igen.')
    if r.returncode == 0:
        return None
    linjer = [l for l in r.stderr.strip().splitlines() if l.strip()]
    aarsag = ' | '.join(linjer[-3:]) if linjer else f'exit {r.returncode}'
    return Fund('compose', None, None, f'docker compose kan ikke laese filen: {aarsag}')


def til_dato(v) -> date | None:
    """`dato` i en undtagelse. ruamel laeser `2026-10-01` som date og
    `"2026-10-01"` som tekst; begge godtages."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, str):
        try:
            return date.fromisoformat(v.strip())
        except ValueError:
            return None
    return None


def daekker(f: Fund, regel: str, service: str, tjenester: set[str]) -> bool:
    """Om en gyldig undtagelse for `service`/`regel` daekker fundet `f`.

    Fundet for en stack uden kontaktperson har ingen service, fordi én label
    daekker hele stacken. Det undtages med en hvilken som helst service i
    filen - den der skulle have baaret labelen. En slaafejl i navnet daekker
    intet, saa undtagelsen meldes doed. Et fund der ikke kan undtages, fx
    proxyens gamle netvaerksnavn, daekkes aldrig.
    """
    if f.regel != regel or f.advarsel or not f.kan_undtages:
        return False
    if f.emne == service:
        return True
    return regel == 'kontakt' and f.emne is None and service in tjenester


def anvend_undtagelser(doc, fund: list[Fund], tjenester: set[str] = frozenset()) -> list[Fund]:
    """Goer fund daekket af gyldige undtagelser til advarsler, og tilfoejer
    fund for undtagelser der selv er forkerte eller doede."""
    if 'x-undtagelser' not in doc:
        return fund
    undtagelser = doc.get('x-undtagelser')
    top_line = key_line(doc, 'x-undtagelser')
    if not isinstance(undtagelser, list):
        fund.append(Fund('undtagelse', None, top_line,
                         '`x-undtagelser` skal vaere en liste af undtagelser med `service`, `regel`, '
                         '`begrundelse`, `godkendt-af` og `dato`.'))
        return fund

    i_dag = date.today()
    for i, u in enumerate(undtagelser):
        line = item_line(undtagelser, i, top_line)
        if not isinstance(u, dict):
            fund.append(Fund('undtagelse', None, line,
                             'undtagelse nr. %d er ikke en mapping med `service`, `regel`, '
                             '`begrundelse`, `godkendt-af` og `dato`.' % (i + 1)))
            continue

        service = u.get('service')
        regel = u.get('regel')
        godkendt_af = u.get('godkendt-af')
        dato = til_dato(u.get('dato'))
        emne = f'{service}/{regel}' if service is not None and regel is not None else 'nr. %d' % (i + 1)

        gyldig = True
        if not isinstance(service, str) or not service.strip():
            fund.append(Fund('undtagelse', None, line,
                             f'undtagelsen {emne} mangler `service` (servicens navn under `services:`; '
                             f'for `eksternt-netvaerk` og `unoedigt-netvaerk` netvaerkets navn).'))
            gyldig = False
        if not isinstance(regel, str) or regel not in REGLER:
            fund.append(Fund('undtagelse', None, key_line(u, 'regel', line),
                             f'undtagelsen {emne} har et ukendt regelnavn `{regel}`. Kendte regler: '
                             f'{", ".join(REGLER)}.'))
            gyldig = False
        if not isinstance(godkendt_af, str) or not godkendt_af.strip():
            fund.append(Fund('undtagelse', None, line,
                             f'undtagelsen {emne} mangler `godkendt-af`. En undtagelse skal have et navn '
                             f'paa den der har godkendt den.'))
            gyldig = False
        if dato is None:
            fund.append(Fund('undtagelse', None, key_line(u, 'dato', line),
                             f'undtagelsen {emne} mangler `dato`, eller datoen er ikke paa formen '
                             f'AAAA-MM-DD.'))
            gyldig = False
        if not gyldig:
            continue

        ramt = False
        for f in fund:
            if daekker(f, regel, service, tjenester):
                f.advarsel = True
                f.besked += f' Undtaget: godkendt af {godkendt_af.strip()} den {dato.isoformat()}.'
                ramt = True
        spaerret = any(f.regel == regel and f.emne == service and not f.kan_undtages for f in fund)
        if not ramt and spaerret:
            fund.append(Fund('undtagelse', None, line,
                             f'undtagelsen {emne} daekker intet, fordi fejlen ikke kan undtages. '
                             f'Ret fejlen og fjern undtagelsen.', advarsel=True))
        elif not ramt:
            fund.append(Fund('undtagelse', None, line,
                             f'undtagelsen {emne} daekker ingen fejl og kan fjernes.', advarsel=True))
        if i_dag - dato > UNDTAGELSE_MAKS_ALDER:
            fund.append(Fund('undtagelse', None, key_line(u, 'dato', line),
                             f'undtagelsen {emne} er fra {dato.isoformat()} og dermed aeldre end et aar. '
                             f'Afgoer om den stadig gaelder, og saet en ny dato.', advarsel=True))
    return fund


def skriv(path: str, fund: Fund) -> None:
    niveau = 'warning' if fund.advarsel else 'error'
    sted = f'file={path}' + (f',line={fund.line}' if fund.line is not None else '')
    emne = f'{fund.emne}: ' if fund.emne is not None else ''
    print(f'::{niveau} {sted}::[{fund.regel}] {emne}{fund.besked}', file=sys.stderr)


def lint(path: Path) -> list[Fund]:
    with open(path, encoding='utf-8') as fh:
        tekst = fh.read()
    try:
        doc = YAML().load(tekst)
    except (YAMLError, DuplicateKeyError) as e:
        line = getattr(getattr(e, 'problem_mark', None), 'line', None)
        # GitHub viser kun foerste linje af en annotation, saa parserens
        # flerlinjede besked foldes sammen til én.
        return [Fund('yaml', None, line + 1 if line is not None else None,
                     'filen kunne ikke laeses som YAML: ' + ' '.join(str(e).split()))]

    fund: list[Fund] = []
    compose = compose_tjek(path)
    if compose is not None:
        fund.append(compose)

    if not isinstance(doc, dict):
        fund.append(Fund('struktur', None, 1, 'filen er ikke en mapping med `services:` paa topniveau.'))
        return fund
    services = doc.get('services')
    if not isinstance(services, dict) or not services:
        fund.append(Fund('struktur', None, key_line(doc, 'services', 1),
                         'filen har ingen `services:`-sektion med mindst en service.'))
        return fund

    for navn, svc in services.items():
        svc_line = key_line(services, navn)
        if not isinstance(svc, dict):
            fund.append(Fund('struktur', str(navn), svc_line, 'servicen er ikke en mapping.'))
            continue
        fund.extend(lint_service(str(navn), svc, svc_line))

    fund.extend(lint_netvaerk(doc))
    fund.extend(lint_netvaerk_brug(services, doc))
    fund.extend(lint_kontakt(services, doc))
    fund.extend(lint_env_filer(path))
    return anvend_undtagelser(doc, fund, {str(n) for n in services})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='Lint en compose-fil mod reglerne i deploy-kontrakten. Exit 0 uden fejl, '
                    '1 ved fejl, 2 ved forkerte argumenter.')
    parser.add_argument('compose_path', help='sti til compose-filen, fx deploy/docker-compose.yml')
    args = parser.parse_args(argv)

    path = Path(args.compose_path)
    if not path.is_file():
        skriv(args.compose_path, Fund('struktur', None, None,
                                       f'compose-filen `{args.compose_path}` findes ikke.'))
        return EXIT_ERROR

    fund = lint(path)
    fund.sort(key=lambda f: (f.line is None, f.line or 0))
    for f in fund:
        skriv(args.compose_path, f)

    fejl = sum(1 for f in fund if not f.advarsel)
    advarsler = sum(1 for f in fund if f.advarsel)
    if fejl:
        print(f'{args.compose_path}: {fejl} fejl, {advarsler} advarsler')
        return EXIT_ERROR
    print(f'{args.compose_path}: ok ({advarsler} advarsler)')
    return EXIT_OK


if __name__ == '__main__':
    sys.exit(main())
