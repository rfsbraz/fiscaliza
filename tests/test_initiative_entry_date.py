"""The presentation date of a deputy's initiative is its Entrada date (#301)."""

import duckdb
import pytest

from app.data import repository
from app.services import deputies
from tests.site_data import build_site_data


@pytest.fixture
def con(tmp_path):
    data_dir = build_site_data(tmp_path, sets=("deputies",))
    c = duckdb.connect(str(data_dir / "current.duckdb"))
    c.execute("drop table if exists initiative_events")
    c.execute(
        "create table initiative_events (legislature varchar, initiative_id bigint, phase varchar, phase_date date)"
    )
    yield c
    c.close()


def events(con, rows):
    con.executemany("insert into initiative_events values (?, ?, ?, ?)", rows)


def initiatives(con, legislature="XVII"):
    return {i["id"]: i for i in deputies.atividades(con, 1, legislature)["iniciativas"]}


def test_presentation_date_is_the_entry_date_when_an_earlier_event_exists(con):
    events(
        con,
        [
            ("XVII", 1, "Publicação", "2025-07-01"),
            ("XVII", 1, "Entrada", "2025-07-07"),
            ("XVII", 1, "Admissão", "2025-07-09"),
            ("XVI", 1, "Entrada", "2024-01-01"),
            ("XVI", 5, "Entrada", "2024-06-03"),
        ],
    )
    latest = initiatives(con)
    assert latest[1]["data_apresentacao"] == "2025-07-07"
    assert latest[1]["data"] == "2025-07-01"
    assert initiatives(con, "XVI")[5]["data_apresentacao"] == "2024-06-03"


def test_repeated_entry_events_use_the_earliest_one_without_duplicating_the_initiative(con):
    events(
        con,
        [
            ("XVII", 1, "Entrada", "2025-07-10"),
            ("XVII", 1, "Entrada", "2025-07-03"),
        ],
    )
    rows = repository.deputy_initiatives_in(con, [1, 90])
    mine = [r for r in rows if r["cadastro_id"] == 1 and r["legislature"] == "XVII"]
    assert len(mine) == 9
    assert {r["total"] for r in mine} == {9}
    assert initiatives(con)[1]["data_apresentacao"] == "2025-07-03"


def test_presentation_date_is_empty_without_a_dated_entry_event(con):
    events(
        con,
        [
            ("XVII", 1, "Publicação", "2025-07-01"),
            ("XVII", 1, "Admissão", "2025-07-02"),
            ("XVII", 2, "Entrada", None),
            ("XVII", 3, "Entrada", "2025-09-01"),
        ],
    )
    found = initiatives(con)
    for n in (1, 2, 7):
        assert found[n]["data_apresentacao"] is None
    assert found[1]["data"] == "2025-07-01"
    assert found[2]["data"] == "2025-08-01"
    assert found[3]["data_apresentacao"] == "2025-09-01"


def test_initiatives_are_ordered_and_limited_by_the_date_shown(con):
    events(con, [("XVII", 1, "Entrada", "2025-10-05")])
    assert list(initiatives(con)) == [1, 4, 3, 11, 2, 10, 9, 8, 7]
    latest = [
        r["initiative_id"] for r in repository.deputy_initiatives_in(con, [1], limit=2) if r["legislature"] == "XVII"
    ]
    assert latest == [1, 4]
