"""L'application du projet : les KPIs presse / joueurs / ventes, leurs graphiques et la fraîcheur.

Lancer en local :   streamlit run app/streamlit_app.py

L'application ne collecte jamais de données pendant qu'un utilisateur attend : elle lit la table
data/processed/games.parquet et sa date de construction (metadata.json), produites par le pipeline,
les dates de collecte (collections.json) et le résumé du monitoring (reports/monitoring.json).
Tous les calculs sont des fonctions de src/projet, testées par pytest.
"""

import math
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
# Une copie du dépôt peut avoir les paquets installés sans le projet lui-même.
# Ajouter src/ au chemin de recherche fait marcher les imports ci-dessous dans les deux cas.
sys.path.insert(0, str(ROOT / "src"))

from projet import ingest, kpis, monitoring  # noqa: E402
from projet.config import load_config  # noqa: E402

TABLE = ROOT / "data" / "processed" / "games.parquet"
METADATA = ROOT / "data" / "processed" / monitoring.METADATA_NAME
FROZEN = ROOT / "data" / "frozen"
BLUE, ORANGE = "#2E86AB", "#F18F01"  # les deux couleurs des graphiques

st.set_page_config(
    page_title="Presse, joueurs et ventes", page_icon=":material/sports_esports:", layout="wide"
)


@st.cache_data(ttl=3600)  # relit le fichier au plus une fois par heure
def load_games() -> pd.DataFrame:
    return pd.read_parquet(TABLE)


@st.cache_data(ttl=3600)
def load_metadata() -> dict | None:
    return monitoring.load_metadata(METADATA)


def number(value: float, pattern: str) -> str:
    """Un nombre mis en forme, ou un tiret quand il n'est pas calculable (trop peu de jeux)."""
    return (
        "—"
        if value is None or (isinstance(value, float) and math.isnan(value))
        else pattern.format(value)
    )


settings = load_config().kpis
games = load_games()
metadata = load_metadata()
full_table = kpis.game_table(games, settings)

st.title("Jeux vidéo : la presse, les joueurs et les ventes")
st.caption(
    "La presse et les joueurs jugent-ils les jeux de la même façon, et les bonnes notes "
    "font-elles vendre ? Sources : ventes VGChartz (scraping), notes presse et joueurs "
    "[RAWG](https://rawg.io). Projet de l'UE Processus Data, M2 SID, Aix-Marseille Université."
)

# ------------------------------------------------------------------- bandeau de fraîcheur
# L'âge est calculé à l'affichage : un résumé ancien resterait vert si le workflow ne tournait plus.
fresh = monitoring.freshness(metadata)
collections = ingest.load_collections(FROZEN)
collection_fresh = {
    source: monitoring.collection_freshness(collections, source, metadata)
    for source in monitoring.SOURCES
}
collected = {
    source: monitoring.collected_rows(collections, source) for source in monitoring.SOURCES
}
rawg_fresh = collection_fresh["rawg"]
if metadata is None:
    st.warning(
        "Date de construction de la table inconnue : lancer `python -m projet.pipeline`, "
        "puis commiter `data/processed/metadata.json`.",
        icon=":material/help:",
    )
else:
    built = fresh["built_at"][:16].replace("T", " ")
    message = (
        f"Table construite le {built} UTC (il y a {fresh['age_days']:.0f} jours), à partir de "
        f"{metadata['rawg_games']} jeux RAWG et d'une copie figée de VGChartz "
        f"(dernière mise à jour d'un jeu : {metadata['vgchartz_last_update']})."
    )
    if rawg_fresh["date"]:
        message += f" Dernière collecte RAWG : {rawg_fresh['date'][:10]}."
    else:
        message += " Date de la dernière collecte RAWG inconnue."
    if fresh["ok"] and rawg_fresh["ok"] and collected["rawg"]["ok"]:
        st.success(message, icon=":material/check_circle:")
    elif fresh["ok"] and rawg_fresh["ok"]:
        st.error(
            f"{message} Cette collecte est vide ou incomplète : voir l'onglet Monitoring.",
            icon=":material/error:",
        )
    else:
        st.error(
            f"{message} Table ou collecte RAWG de plus de {monitoring.MAX_AGE_DAYS} jours, ou de "
            "date inconnue : le rafraîchissement hebdomadaire (chaque lundi) est peut-être cassé.",
            icon=":material/error:",
        )

# ----------------------------------------------------------------------------- filtres
with st.sidebar:
    st.header("Filtres")
    first_year, last_year = settings.study_years
    years = st.slider(
        "Années de sortie", min_value=first_year, max_value=last_year, value=(first_year, last_year)
    )
    big_label, other_label = settings.publisher_labels
    kind = st.radio(
        "Éditeurs",
        ["Tous", big_label, other_label],
        help=f"Gros éditeur : au moins {settings.big_publisher_min_games} jeux dans l'étude.",
    )
    st.caption(
        f"Jeux étudiés : un jeu compte une fois, avec une note presse (Metascore) et une note "
        f"joueurs RAWG fondée sur au moins {settings.min_votes} votes."
    )

table = kpis.filter_table(
    full_table, years=years, publisher_kind=None if kind == "Tous" else kind, settings=settings
)
st.sidebar.metric("Jeux après filtres", f"{len(table)} / {len(full_table)}")
if len(table) < 10:
    st.warning(
        "Moins de 10 jeux avec ces filtres : la plupart des indicateurs ne sont pas calculables. "
        "Élargir la période ou choisir « Tous » les éditeurs.",
        icon=":material/filter_alt_off:",
    )

tab_kpis, tab_scores, tab_sales, tab_data, tab_monitoring = st.tabs(
    ["Indicateurs", "Presse contre joueurs", "Ventes", "Données", "Monitoring"]
)

# ------------------------------------------------------------------------- Indicateurs
with tab_kpis:
    st.subheader("La presse et les joueurs sont-ils d'accord ?")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Jeux analysés", len(table), border=True)
    col2.metric(
        "Écart médian presse − joueurs",
        number(kpis.median_critic_user_gap(table), "{:+.1f} pts"),
        border=True,
    )
    col3.metric(
        "Jeux mieux notés par la presse",
        number(kpis.share_press_higher(table), "{:.0%}"),
        border=True,
    )
    col4.metric(
        "Accord presse / joueurs",
        number(kpis.press_player_agreement(table), "{:.2f}"),
        border=True,
    )
    st.caption(
        "Les deux notes sont ramenées sur 100 (note joueurs RAWG sur 5 × 20). "
        "Écart médian : médiane de (note presse − note joueurs) ; positif = la presse note plus "
        "haut. Accord : corrélation de Spearman entre les deux notes, de −1 (opposées) à 1 "
        "(mêmes classements)."
    )

    st.subheader("Les bonnes notes font-elles vendre ?")
    col1, col2, col3, col4 = st.columns(4)
    consensus = kpis.consensus_share(table, settings) if len(table) else float("nan")
    col1.metric("Jeux en consensus", number(consensus, "{:.0%}"), border=True)
    press_high, press_ref = settings.press_high_band, settings.press_reference_band
    col2.metric(
        "Ventes : effet de la presse",
        number(kpis.sales_lift_press(table, settings), "× {:.1f}"),
        help=f"Ventes médianes des jeux notés plus de {press_high[0]:g} par la presse, divisées "
        f"par celles des jeux notés de {press_ref[0]:g} à {press_ref[1]:g}.",
        border=True,
    )
    players_high, players_ref = settings.players_high_band, settings.players_reference_band
    col3.metric(
        "Ventes : effet des joueurs",
        number(kpis.sales_lift_players(table, settings), "× {:.1f}"),
        help=f"Ventes médianes des jeux notés plus de {players_high[0]:g}/5 par les joueurs, "
        f"divisées par celles des jeux notés de {players_ref[0]:g} à {players_ref[1]:g}/5.",
        border=True,
    )
    col4.metric(
        "Lien ventes ↔ presse / joueurs",
        f"{number(kpis.sales_correlation(table, 'press_100'), '{:.2f}')} / "
        f"{number(kpis.sales_correlation(table, 'players_100'), '{:.2f}')}",
        border=True,
    )
    st.caption(
        "Consensus : jeux au-dessus de la médiane chez la presse et chez les joueurs, ou en "
        "dessous chez les deux. Ventes « × n » : ventes médianes du groupe le mieux noté divisées "
        "par celles du groupe de référence (Metascore sur 100, note joueurs RAWG sur 5). "
        "Lien : corrélation de Spearman entre les ventes et chaque note. Les ventes ne sont "
        "connues que pour les jeux suivis par VGChartz, surtout les gros titres."
    )

# -------------------------------------------------------------- Presse contre joueurs
with tab_scores:
    left, right = st.columns([3, 2])
    with left.container(border=True):
        st.subheader("Note presse contre note joueurs")
        st.scatter_chart(
            table.rename(columns={"quadrant": "Groupe"}),
            x="press_100",
            y="players_100",
            color="Groupe",
            x_label="Note presse (Metascore, sur 100)",
            y_label="Note joueurs (RAWG, ramenée sur 100)",
            height=380,
        )
    with right.container(border=True):
        st.subheader("Consensus et désaccords")
        shares = (kpis.quadrant_shares(table, settings) * 100).rename("% des jeux")
        st.bar_chart(
            shares, y_label="% des jeux", color=BLUE, horizontal=True, sort=False, height=380
        )
        st.caption(
            "Chaque jeu est au-dessus ou en dessous de la médiane chez la presse et chez les "
            "joueurs (rangs calculés sur tous les jeux étudiés)."
        )

    with st.container(border=True):
        st.subheader("Écart presse − joueurs selon l'année de sortie")
        by_year = kpis.gap_by_year(table, settings)
        if by_year.empty:
            st.info(
                f"Pas d'année avec au moins {settings.min_games_per_year} jeux dans cette "
                "sélection : le graphique apparaîtra avec plus de données RAWG."
            )
        else:
            by_year.index = by_year.index.astype(str)
            st.line_chart(
                by_year["gap"], x_label="Année de sortie", y_label="Écart médian (points sur 100)",
                color=ORANGE,
            )  # fmt: skip

    st.subheader("Les plus grands désaccords")
    st.dataframe(
        kpis.top_disagreements(table, n=10),
        hide_index=True,
        column_config={
            "title": "Jeu",
            "release_year": st.column_config.NumberColumn("Sortie", format="%d"),
            "publisher": "Éditeur",
            "press_100": st.column_config.NumberColumn("Presse /100", format="%.0f"),
            "players_100": st.column_config.NumberColumn("Joueurs /100", format="%.0f"),
            "gap": st.column_config.NumberColumn("Écart (pts)", format="%+.0f"),
            "sales_m": st.column_config.NumberColumn("Ventes (M)", format="%.2f"),
            "preferred_by": "Préféré par",
        },
    )

# ------------------------------------------------------------------------------- Ventes
with tab_sales:
    left, right = st.columns(2)
    for column, edges, title, container in [
        ("press_100", settings.press_bands, "Selon la note presse (Metascore)", left),
        ("rawg_rating", settings.players_bands, "Selon la note joueurs (RAWG, sur 5)", right),
    ]:
        with container.container(border=True):
            st.subheader(f"Ventes médianes {title[0].lower()}{title[1:]}")
            bands = kpis.median_sales_by_band(table, column, edges).set_index("band")
            st.bar_chart(
                bands["sales_median_m"].rename("Ventes médianes (M)"),
                x_label="Tranche de note",
                y_label="Millions d'unités (médiane)",
                color=BLUE if column == "press_100" else ORANGE,
                sort=False,
                height=320,
            )
            counts = ", ".join(f"{band} : {n}" for band, n in bands["n"].items())
            st.caption(f"Jeux avec des ventes connues par tranche — {counts}.")

    left, right = st.columns([3, 2])
    with left.container(border=True):
        st.subheader("Gros éditeurs contre les autres")
        st.dataframe(
            kpis.publisher_comparison(table, settings),
            column_config={
                "n": "Jeux",
                "sales_median_m": st.column_config.NumberColumn(
                    "Ventes médianes (M)", format="%.2f"
                ),
                "press": st.column_config.NumberColumn("Presse médiane /100", format="%.0f"),
                "gap": st.column_config.NumberColumn("Écart médian (pts)", format="%+.1f"),
            },
        )
    with right.container(border=True):
        st.subheader("Sorties de fin d'année")
        months = ", ".join(str(month) for month in settings.year_end_months)
        st.metric(
            f"Jeux sortis en fin d'année (mois {months})",
            number(kpis.year_end_share(table, settings), "{:.0%}"),
        )
        st.metric(
            "Leurs ventes médianes contre le reste de l'année",
            number(kpis.year_end_sales_ratio(table, settings), "× {:.1f}"),
        )

# ------------------------------------------------------------------------------ Données
with tab_data:
    if metadata is not None:
        col1, col2, col3, col4 = st.columns(4)
        col1.metric(
            "Lignes de la table (jeu × console)",
            f"{metadata['table_rows']:,}".replace(",", " "),
            border=True,
        )
        col2.metric("Jeux dans la copie RAWG", metadata["rawg_games"], border=True)
        col3.metric("Lignes reliées à RAWG", metadata["rows_matched_in_rawg"], border=True)
        col4.metric("Jeux étudiés (toute la période)", len(full_table), border=True)

    st.subheader("Les deux sources disent-elles la même chose ?")
    coherence = kpis.source_coherence(games, settings)
    col1, col2, col3 = st.columns(3)
    col1.metric("Accord VGChartz / RAWG", number(coherence["spearman"], "{:.2f}"), border=True)
    col2.metric(
        "Écart médian VGChartz − RAWG", number(coherence["median_diff"], "{:+.1f} pts"), border=True
    )
    col3.metric(
        f"Notes à moins de {settings.close_scores_points:g} points",
        number(coherence["share_close"], "{:.0%}"),
        border=True,
    )
    st.caption(
        "Note presse VGChartz (sur 10, × 10) comparée au Metascore RAWG, pour les jeux notés par "
        "les deux sources. Une forte cohérence permet de s'appuyer sur RAWG seul."
    )
    st.info(
        "Limites : les jeux sont reliés entre VGChartz et RAWG par leur titre normalisé ; les "
        "ventes VGChartz couvrent surtout les gros titres, et de moins en moins de jeux après "
        "2017 ; les tableaux de cette page ne sont ni des ventes totales du marché, ni un "
        "échantillon représentatif de tous les jeux.",
        icon=":material/info:",
    )

# --------------------------------------------------------------------------- Monitoring
STATES = {True: "Oui", False: "Non", None: "—"}


def spaced(value: int | None) -> str:
    return "—" if value is None else f"{value:,}".replace(",", " ")


with tab_monitoring:
    # Petit fichier, relu à chaque affichage : None tant que le monitoring n'a pas été lancé.
    report = monitoring.load_metadata(monitoring.REPORTS_DIR / monitoring.SUMMARY_NAME)

    st.subheader("Fraîcheur et lignes collectées")
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "Source": monitoring.SOURCE_LABELS[source],
                    "Date": (age["date"] or "inconnue")[:10],
                    "Nature de la date": age["basis"] or "—",
                    "Âge (jours)": age["age_days"],
                    "Maximum (jours)": age["max_age_days"],
                    "Assez récente": STATES[age["ok"]],
                    "Lignes collectées": spaced(rows["rows_collected"]),
                    "Lignes avant fusion": spaced(rows["rows_before"]),
                    "Collecte": rows["status"],
                    "Si le contrôle échoue": "Workflow en échec"
                    if source in monitoring.BLOCKING_SOURCES
                    else "Avertissement",
                }
                for source, age in collection_fresh.items()
                for rows in [collected[source]]
            ]
        ),
        hide_index=True,
    )
    st.caption(
        "Âges calculés à l'ouverture de la page. Une collecte est incomplète quand elle donne "
        f"moins de {monitoring.MIN_ROWS_RATIO:.0%} des lignes déjà présentes dans la copie figée. "
        "Une collecte sans aucune ligne met toujours le workflow en échec."
    )

    st.subheader("Alertes")
    # Les valeurs manquantes viennent du rapport ; fraîcheur et lignes sont celles du moment.
    current = {
        "freshness": collection_fresh,
        "collected_rows": collected,
        "missing_values": report["missing_values"] if report else {},
    }
    problems, notices = monitoring.failed_checks(current), monitoring.warnings(current)
    for problem in problems:
        st.error(problem, icon=":material/error:")
    for notice in notices:
        st.warning(notice, icon=":material/warning:")
    if not problems and not notices:
        st.success("Aucune alerte.", icon=":material/check_circle:")

    if report is None:
        st.info(
            "Pas encore de rapport (valeurs manquantes, dérive) : lancer "
            "`python -m projet.monitoring`, puis commiter `reports/monitoring.json`.",
            icon=":material/info:",
        )
    else:
        st.caption(
            f"Rapport du {report['generated_at'][:16].replace('T', ' ')} UTC, pour les valeurs "
            "manquantes et la dérive."
        )
        st.subheader("Valeurs manquantes par colonne")
        tables = {"games": "Table des jeux", "rawg": "RAWG brut"}
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Table": tables[name],
                        "Colonne": column,
                        "Manquantes": 100 * result["missing_share"],
                        "Seuil": 100 * result["max_share"],
                        "Sous le seuil": STATES[result["ok"]],
                    }
                    for name, columns in report["missing_values"].items()
                    for column, result in columns.items()
                ]
            ),
            hide_index=True,
            column_config={
                "Manquantes": st.column_config.NumberColumn(format="%.1f %%"),
                "Seuil": st.column_config.NumberColumn(format="%.1f %%"),
            },
        )

        st.subheader("Dérive depuis la collecte précédente")
        st.caption(
            "La dérive est un signal à examiner, pas une panne : de nouvelles sorties ou de "
            "nouveaux votes peuvent déplacer les distributions. Elle ne bloque jamais le workflow. "
            f"Score : distance entre les deux collectes, signalée au-dessus de "
            f"{monitoring.DRIFT_THRESHOLD:g}."
        )
        for source, drift in report["drift"].items():
            label = monitoring.SOURCE_LABELS[source]
            if drift["reason"]:
                st.info(f"{label} : dérive {drift['status']} ({drift['reason']}).")
            if drift["rows"]:
                rows = drift["rows"]
                st.markdown(
                    f"**{label}** : {spaced(rows['previous'])} lignes avant la dernière collecte, "
                    f"{spaced(rows['current'])} après (variation signalée au-delà de "
                    f"± {rows['max_change']:.0%} : {STATES[rows['drifted']].lower()})."
                )
            if drift["columns"]:
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Colonne": column,
                                "Score": result["score"],
                                "Seuil": result["threshold"],
                                "Dérive": STATES[result["drifted"]],
                            }
                            for column, result in drift["columns"].items()
                        ]
                    ),
                    hide_index=True,
                )
