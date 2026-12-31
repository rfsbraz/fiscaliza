"""The methodology page, /metodologia (#113, second half)."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "frontend" / "src"
APP = SRC / "App.jsx"
PAGE = SRC / "components" / "Metodologia.jsx"
CONTENT = SRC / "content" / "metodologia.md"
spec = importlib.util.spec_from_file_location("pages", ROOT / "deploy" / "pages.py")
pages = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pages)
COVERAGE = (
    "Mesmo nesse período, os ficheiros da AR só incluem as pessoas que constam das listas da XVII Legislatura,"
    " incluindo suplentes. Quem já não está nessas listas não tem declaração nos dados abertos, mesmo que a"
    " tenha entregue na altura. Os dados têm declaração para {com_declaracao} de {total} deputados com mandato"
    " da XI à XV Legislatura."
)
FORM = "https://github.com/rfsbraz/parlamento-aberto/issues/new?template=correcao-de-dados.yml"

SECTIONS = [
    "Fontes e licença",
    "Data dos dados",
    "Presenças no Plenário",
    "Data de apresentação das iniciativas",
    "Taxa de aprovação de iniciativas",
    "Sentido de voto",
    "Decisões do Plenário",
    "Intervenções",
    "Declarações de interesses",
    "Eleitos, em exercício e mandatos suspensos",
    "I Legislatura: I-A e I-B",
    "Sessões plenárias",
    "Páginas de votação",
    "Lacunas conhecidas",
    "Reportar um erro nos dados",
]


def test_route_footer_link_and_page():
    app = APP.read_text()
    route = app.index('<Route path="/metodologia" element={<Metodologia />} />')
    assert route < app.index('<Route path="*" element={<NotFound />} />')
    assert 'to="/metodologia"' in app
    assert "Metodologia e fontes" in app
    # deploy/pages.py writes metodologia.html with the page's own title (tests/test_route_heads.py).
    assert pages.STATIC_ROUTES["/metodologia"][0] == "Metodologia e fontes"


def test_content_has_the_reviewed_sections_in_order():
    text = CONTENT.read_text()
    assert text.startswith("# Metodologia e fontes\n")
    assert re.findall(r"^## (.+)$", text, flags=re.M) == SECTIONS


def test_content_has_no_reviewer_notes():
    text = CONTENT.read_text()
    assert "<!--" not in text and "VERIFICAR" not in text and "Reviewer" not in text
    # The seated count is dated to the data, as on the site (#125).
    assert "com lugar na data dos dados" in text and "com lugar hoje" not in text
    # Only the placeholders the page fills in.
    assert set(re.findall(r"\{(\w+)\}", text)) == {"source_updated", "tag", "n", "com_declaracao", "total"}


def test_declaration_coverage_line_as_confirmed():
    text = CONTENT.read_text()
    assert COVERAGE in text
    # The coverage line now says precisely who is missing, so the vaguer phrases go.
    assert "e só de parte deles" not in text
    assert "e só para parte dos deputados" not in text
    assert "- **Declarações de interesses:** só da XI à XV nos dados abertos da AR. A XVI" in text


UPDATES = (
    "Os dados são atualizados automaticamente sempre que o parlamento-aberto publica alterações, "
    "e só depois de o site passar todos os testes. A data dos dados está indicada no site."
)


def test_update_line_describes_the_automatic_pin_move():
    text = CONTENT.read_text()
    assert UPDATES in text
    assert "de forma deliberada" not in text
    # The site does show the data date: in the footer on every page and on this page.
    assert "atualizados a ${sourceUpdated}" in (SRC / "components" / "DataAttribution.jsx").read_text()
    assert "- Dados da AR atualizados a: {source_updated}" in text


def test_errors_go_to_the_correction_form_with_no_contact_address():
    text = CONTENT.read_text()
    assert FORM in text
    assert "erros no próprio site" in text
    assert "@" not in text and "mailto:" not in text
    assert "mailto:" not in PAGE.read_text()


def test_page_reads_the_data_date_tag_and_interventions_and_is_indexable():
    page = PAGE.read_text()
    assert "apiFetch('health')" in page
    assert "source_updated" in page and "tag" in page
    # The data date reads dd/mm/aaaa, as in the footer and the freshness bar (#186).
    assert "source_updated: formatDate(body.data?.source_updated)" in page
    assert "apiFetch('legislaturas')" in page and "intervencoes_publicadas" in page
    assert "cobertura_declaracoes" in page and "com_declaracao" in page
    assert "metodologia.md?raw" in page
    assert "noindex" not in page and "robots" not in page


def test_vote_pages_publish_their_rules():
    # #191: what the page of a vote shows and what it never infers.
    text = CONTENT.read_text()
    section = text.split("## Páginas de votação", 1)[1].split("\n## ", 1)[0]
    for rule in (
        "por unanimidade",
        "PS (1 deputado)",
        "se são a mesma pessoa",
        "sem grupo",
        "Não calculamos margens",
        "secretas",
        "página da iniciativa",
        "XVII",
    ):
        assert rule in section, rule


def test_decision_rule_is_published_as_the_code_applies_it():
    # #263: the page states the same phases and types the selection uses.
    from app.data import repository

    section = CONTENT.read_text().split("## Decisões do Plenário\n", 1)[1].split("\n## ", 1)[0]
    for phase in repository.DECISION_FINAL_PHASES + (repository.DECISION_GENERALITY_PHASE,):
        assert f'"{phase}"' in section
    assert "propostas de lei" in section and "Orçamento do Estado" in section
    assert "escolha editorial" in section


def test_home_decision_cards_are_described():
    # #264: what the home page cards show and what the Government box counts.
    section = CONTENT.read_text().split("## Decisões do Plenário\n", 1)[1].split("\n## ", 1)[0]
    assert "página inicial" in section
    assert "posições dos grupos tal como a AR as publica" in section
    assert "não mostramos grupos" in section  # unanimous votes
    assert "projetos de resolução" in section
    assert "iniciativas do Governo" in section and "autoria" in section


def test_sources_are_the_ar_plus_cne_sgmai_as_the_pinned_release_ships_them():
    # #294: LICENSE-DATA of parlamento-aberto, points 3 and 4, and the pinned release: its manifest
    # marks the EpT data "não publicado" and the interest register covers only XI to XV, from the AR.
    text = CONTENT.read_text()
    sources = text.split("## Fontes e licença\n", 1)[1].split("\n## ", 1)[0]
    assert "Todos os números do Fiscaliza vêm dos dados abertos" not in text
    assert "Não usamos outras fontes" not in text
    assert "dados abertos da Assembleia da República (AR)" in sources
    assert "Comissão Nacional de Eleições (CNE)" in sources
    assert "Secretaria-Geral do Ministério da Administração Interna (SGMAI)" in sources
    assert "relações dos deputados eleitos publicadas no Diário da República, nas cópias da CNE" in sources
    assert "Fonte: CNE (1979 a 2005) e SGMAI (2009 a 2025)" in sources
    # The EpT data is not in the release yet, and will be outside the CC BY with its own terms.
    assert "Entidade para a Transparência (EpT)" in sources
    assert "ainda não está publicado" in sources and "ainda não estão na release de dados publicada" in sources
    assert "fora da CC BY 4.0" in sources and "LICENSE-DATA" in sources
    # The coalition page says where its seat counts come from.
    coalitions = text.split("## Eleitos, em exercício e mandatos suspensos\n", 1)[1].split("\n## ", 1)[0]
    assert "CNE e da SGMAI" in coalitions


def test_every_attribution_credits_the_same_election_sources():
    # #296: the methodology citation, the footer, the /dados licence box and the README agree.
    election = "Fonte: CNE (1979 a 2005) e SGMAI (2009 a 2025), resultados das eleições para a Assembleia da República."
    elected = "Fonte: CNE, relação dos deputados eleitos publicada no Diário da República."
    assert election in CONTENT.read_text() and elected in CONTENT.read_text()
    sources = (SRC / "content" / "sources.js").read_text()
    assert election in sources and elected in sources
    for name in ("DataAttribution.jsx", "Dados.jsx"):
        assert "content/sources" in (SRC / "components" / name).read_text(), name
    readme = (ROOT / "README.md").read_text().split("## Licença", 1)[1]
    for credit in ("CNE (1979 a 2005)", "SGMAI (2009 a 2025)", "Diário da República"):
        assert credit in readme, credit
