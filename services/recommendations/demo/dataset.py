"""The synthetic demo dataset (design D13): clearly invented, Spanish-language, no real people.

Everything here is made up for the Stage II demonstration: the organizers, venues, events, prices
and the customers. Nothing is real data, and it validates the pipeline, not real-world quality.
Every user is named `demo-...` with a `(demo)` display name.

- 24 events at several venues, from three organizers; start dates are offsets from the run time,
  so the events are always in the future when the seed runs;
- three customer personas with a history (a jazz fan, a theatre and comedy fan, a football fan)
  plus one cold-start customer with no purchases;
- no event carries a category: the proposal leaves categories to Stage III, so the themes only
  live in the names and descriptions, which is what the lexical ranking reads.

No password or token lives here: the seed reads the demo password from the environment.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class Zone:
    name: str
    price_minor: int
    capacity: int
    currency: str = "ARS"


@dataclass(frozen=True)
class Organizer:
    key: str
    username: str
    display_name: str


@dataclass(frozen=True)
class DemoEvent:
    key: str
    name: str
    description: str
    venue: str
    organizer: str
    starts_in_days: int
    zones: tuple[Zone, ...]
    start_hour: int = 21  # UTC
    duration_hours: int = 3


@dataclass(frozen=True)
class Purchase:
    event: str
    tickets: int
    zone: str = "General"


@dataclass(frozen=True)
class Persona:
    username: str
    display_name: str
    purchases: tuple[Purchase, ...] = ()


def schedule(event: DemoEvent, now: datetime) -> tuple[datetime, datetime]:
    """Start and end of the event for a run at `now`: the offset in days, at a fixed hour."""
    day = now + timedelta(days=event.starts_in_days)
    start = day.replace(hour=event.start_hour, minute=0, second=0, microsecond=0)
    return start, start + timedelta(hours=event.duration_hours)


ORGANIZERS = (
    Organizer("aurora", "demo-org-aurora", "Producciones Aurora (demo)"),
    Organizer("delta", "demo-org-delta", "Espectáculos Delta (demo)"),
    Organizer("faro", "demo-org-faro", "Cultura Faro (demo)"),
)


def _zones(general: int, general_price: int, vip: int, vip_price: int) -> tuple[Zone, ...]:
    return (Zone("General", general_price, general), Zone("VIP", vip_price, vip))


JAZZ = "Concierto de jazz en vivo con saxo, piano e improvisación."
TEATRO = "Obra de teatro con actores, dirección y escenografía."
COMEDIA = "Comedia y humor con stand-up, risas y monólogos."
FUTBOL = "Fútbol con hinchada, equipos, goles y árbitro."
BASQUET = "Básquet con hinchada, equipos y triples."
FAMILIA = "Espectáculo para chicos y toda la familia con cuentos y canciones."
TECNOLOGIA = "Charlas y talleres de software, datos y desarrollo."
MUSICA = "Concierto en vivo con banda y público."


def _text(unique: str, theme: str) -> str:
    """The description: what is special about the event, then the theme sentence of its cluster.

    The theme sentences are what the lexical ranking matches. No marker text is repeated in every
    event on purpose: a word shared by all events would make every event look a little similar to
    every history. The data is marked as synthetic by the `(demo)` display names and `demo-` users.
    """
    return f"{unique} {theme}"


EVENTS = (
    # Jazz
    DemoEvent(
        "jazz-cuarteto",
        "Noche de jazz con cuarteto",
        _text("Un cuarteto toca standards en una sala íntima.", JAZZ),
        "Sala Los Cedros",
        "aurora",
        7,
        _zones(180, 1800000, 30, 3500000),
    ),
    DemoEvent(
        "jazz-big-band",
        "Big band de jazz de domingo",
        _text("Una big band de dieciséis músicos toca swing para bailar.", JAZZ),
        "Club de Jazz La Esquina",
        "aurora",
        14,
        _zones(220, 2000000, 40, 3800000),
    ),
    DemoEvent(
        "jazz-bossa-trio",
        "Trío de bossa nova y jazz",
        _text("Un trío mezcla bossa nova con jazz moderno.", JAZZ),
        "Café Cultural Riachuelo",
        "aurora",
        9,
        _zones(120, 1500000, 20, 3000000),
    ),
    DemoEvent(
        "jazz-blues-club",
        "Blues y jazz en el club",
        _text("Una banda local y músicos invitados tocan blues.", JAZZ),
        "Club de Jazz La Esquina",
        "aurora",
        21,
        _zones(200, 1700000, 30, 3300000),
    ),
    DemoEvent(
        "jazz-latino-festival",
        "Festival de jazz latino",
        _text("Un festival al aire libre con tres bandas y percusión.", JAZZ),
        "Anfiteatro del Parque Norte",
        "aurora",
        40,
        _zones(600, 2800000, 60, 5500000),
    ),
    DemoEvent(
        "jazz-guitarras",
        "Guitarras y jazz manouche",
        _text("Dos guitarristas tocan jazz manouche con contrabajo.", JAZZ),
        "Sala Los Cedros",
        "aurora",
        26,
        _zones(110, 1600000, 20, 3100000),
    ),
    # Theatre
    DemoEvent(
        "teatro-drama-tren",
        "Teatro: El último tren, un drama",
        _text("Una familia espera un tren que no llega.", TEATRO),
        "Teatro Municipal del Sur",
        "delta",
        8,
        _zones(250, 2100000, 30, 3900000),
    ),
    DemoEvent(
        "teatro-obra-casa",
        "Teatro clásico: La casa del lago",
        _text("Un elenco numeroso, vestuario de época y una trama de secretos.", TEATRO),
        "Teatro La Parra",
        "delta",
        16,
        _zones(140, 1900000, 20, 3400000),
    ),
    DemoEvent(
        "teatro-musical-voces",
        "Teatro musical: Voces de barrio",
        _text("Canciones originales sobre la vida de un barrio, con coro.", TEATRO),
        "Teatro Municipal del Sur",
        "delta",
        25,
        _zones(300, 2300000, 40, 4300000),
    ),
    DemoEvent(
        "teatro-experimental-espejos",
        "Teatro experimental: Espejos",
        _text("Luces y espejos para un público reducido.", TEATRO),
        "Teatro La Parra",
        "delta",
        13,
        _zones(90, 1600000, 10, 3000000),
    ),
    # Comedy
    DemoEvent(
        "standup-sin-filtro",
        "Noche de stand-up: risas sin filtro",
        _text("Cuatro cómicos hablan de la vida cotidiana.", COMEDIA),
        "Café Teatro La Risa",
        "delta",
        10,
        _zones(110, 1200000, 15, 2400000),
    ),
    DemoEvent(
        "comedia-impro",
        "Comedia de improvisación",
        _text("Un elenco improvisa escenas con ideas del público.", COMEDIA),
        "Teatro La Parra",
        "delta",
        15,
        _zones(130, 1300000, 15, 2500000),
    ),
    DemoEvent(
        "standup-festival-humor",
        "Festival de humor y stand-up",
        _text("Diez cómicos en dos escenarios durante toda la noche.", COMEDIA),
        "Teatro Municipal del Sur",
        "delta",
        32,
        _zones(650, 1900000, 70, 4000000),
    ),
    # Sport
    DemoEvent(
        "futbol-clasico-barrio",
        "Fútbol: el clásico del barrio",
        _text("Los dos equipos rivales del barrio, con banderas.", FUTBOL),
        "Estadio Municipal Don Pedro",
        "faro",
        6,
        _zones(900, 1600000, 100, 4500000),
    ),
    DemoEvent(
        "futbol-copa-juvenil",
        "Copa juvenil de fútbol",
        _text("Ocho equipos de la región juegan todo el día.", FUTBOL),
        "Estadio Municipal Don Pedro",
        "faro",
        19,
        _zones(500, 900000, 40, 2200000),
    ),
    DemoEvent(
        "futbol-femenino-semifinal",
        "Fútbol femenino: semifinal del torneo",
        _text("La semifinal con los mejores equipos de la liga.", FUTBOL),
        "Cancha del Club Atlético Norte",
        "faro",
        23,
        _zones(450, 1100000, 40, 2600000),
    ),
    DemoEvent(
        "futbol-amistoso-internacional",
        "Fútbol: amistoso internacional",
        _text("Dos selecciones se enfrentan con el estadio lleno.", FUTBOL),
        "Estadio Municipal Don Pedro",
        "faro",
        45,
        _zones(1200, 2400000, 120, 6000000),
    ),
    DemoEvent(
        "futbol-ascenso",
        "Fútbol del ascenso: fecha de local",
        _text("Un partido de ascenso con entradas populares.", FUTBOL),
        "Cancha del Club Atlético Norte",
        "faro",
        33,
        _zones(400, 800000, 30, 1800000),
    ),
    DemoEvent(
        "basquet-liga-local",
        "Básquet: partido de la liga nacional",
        _text("Dos equipos de la región se enfrentan en la liga.", BASQUET),
        "Polideportivo Central",
        "faro",
        12,
        _zones(350, 1300000, 30, 3000000),
    ),
    # Other music
    DemoEvent(
        "rock-tributo",
        "Tributo al rock nacional",
        _text("Una banda repasa los clásicos del rock nacional.", MUSICA),
        "Arena Metropolitana",
        "aurora",
        18,
        _zones(700, 2200000, 80, 4800000),
    ),
    DemoEvent(
        "tango-milonga",
        "Gran milonga de tango",
        _text("Una orquesta típica de tango y clases para principiantes.", MUSICA),
        "Sala Los Cedros",
        "aurora",
        11,
        _zones(160, 1400000, 20, 2800000),
    ),
    # Family
    DemoEvent(
        "familia-titeres",
        "Función de títeres para toda la familia",
        _text("Títeres y marionetas en un teatro de bolsillo.", FAMILIA),
        "Plaza de las Artes",
        "delta",
        17,
        _zones(100, 800000, 10, 1500000),
    ),
    DemoEvent(
        "familia-circo",
        "Circo familiar bajo la carpa",
        _text("Acróbatas, payasos y malabaristas bajo la carpa.", FAMILIA),
        "Plaza de las Artes",
        "faro",
        30,
        _zones(260, 1000000, 20, 2000000),
    ),
    # Tech
    DemoEvent(
        "tech-conferencia-software",
        "Conferencia de desarrollo de software",
        _text("Un día de charlas sobre arquitectura, pruebas y operaciones.", TECNOLOGIA),
        "Centro de Convenciones del Río",
        "faro",
        50,
        _zones(300, 3000000, 30, 6500000),
    ),
)

PERSONAS = (
    Persona(
        "demo-jazz",
        "Julia Jazz (demo)",
        (
            Purchase("jazz-cuarteto", 2),
            Purchase("jazz-big-band", 1),
            Purchase("jazz-bossa-trio", 1),
        ),
    ),
    Persona(
        "demo-escena",
        "Esteban Escena (demo)",
        (
            Purchase("teatro-drama-tren", 2),
            Purchase("teatro-musical-voces", 1),
            Purchase("standup-sin-filtro", 1),
            Purchase("comedia-impro", 1),
        ),
    ),
    Persona(
        "demo-futbol",
        "Fabián Fútbol (demo)",
        (
            Purchase("futbol-clasico-barrio", 3),
            Purchase("futbol-copa-juvenil", 1),
            Purchase("futbol-femenino-semifinal", 1),
        ),
    ),
)

# A customer with no purchases: Recommendations answers with the popularity list (design D4).
COLD_START = Persona("demo-recien-llegado", "Rocío Recién Llegada (demo)")
