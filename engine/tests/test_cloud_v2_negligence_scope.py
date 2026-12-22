"""Select sources narrowly when the facts support third-party property damage."""
import pytest

from VietLawAssist_Cloud_V2.contracts.solver_models import ArchetypeMode
from VietLawAssist_Cloud_V2.rag import legal_topics
from VietLawAssist_Cloud_V2.rag.query_parser import parse_legal_query


CASE = (
    "Anh Khoa đặt chậu cây ngoài cửa sổ mà quên cố định chân đế. "
    "Khoa không lường trước chậu sẽ rơi, nhưng phải và có thể thấy trước hậu quả. "
    "Chậu rơi làm vỡ kính xe của người đi đường. Hãy phân tích cấu thành vi phạm."
)


def assess(query, mode=ArchetypeMode.VPPL_ELEMENTS):
    return legal_topics.third_party_negligence(parse_legal_query(query, mode=mode))


@pytest.mark.parametrize("query", [
    CASE,
    CASE.replace("kính xe của người đi đường", "mái kính của nhà hàng xóm"),
    (
        "Khi chuyển giá sách, chị Giang bỏ qua nêm giữ bánh xe. Giang không biết giá sẽ trượt, "
        "nhưng trong tình huống đó phải biết và có thể biết điều này. "
        "Giá trượt trực tiếp làm hư tủ lạnh đang đặt trên hiên nhà liền kề, "
        "thiệt hại đã xác định. Không có bất khả kháng hay lỗi của chủ tủ lạnh. "
        "Phân tích cấu thành vi phạm của Giang."
    ),
    CASE.replace("Anh Khoa", "Theo BLDS 2015, anh Khoa").replace("Chậu rơi", "Không có sự kiện bất khả kháng. Chậu rơi"),
    CASE.replace("vi phạm.", "vi phạm và trách nhiệm bồi thường ngoài hợp đồng."),
    CASE.replace("Anh Khoa", "Theo Bộ luật Dân sự năm 2015, anh Khoa"),
    CASE.replace(
        "không lường trước chậu sẽ rơi, nhưng phải và có thể thấy trước hậu quả",
        "không thấy trước hậu quả dù phải thấy trước và có thể thấy trước",
    ).replace("Hãy phân tích", "Không có bất khả kháng hoặc lỗi của bên bị thiệt hại. Hãy phân tích"),
])
def test_unpriced_third_party_property_damage(query):
    assert assess(query)


@pytest.mark.parametrize(("old", "new"), [
    ("kính xe của người đi đường", "kính xe của chính Khoa"),
    ("kính xe của người đi đường", "mái hiên nhà bên cạnh thuộc sở hữu của chính Khoa"),
    ("làm vỡ", "không làm vỡ"),
    ("làm vỡ", "có thể làm vỡ"),
    ("làm vỡ", "suýt làm vỡ"),
    ("làm vỡ", "chưa rõ có làm vỡ"),
    ("làm vỡ kính xe của người đi đường", "làm mất tiền bán hàng của người đi đường"),
    ("làm vỡ kính xe của người đi đường", "làm vỡ kính xe của người đi đường và gây thương tích"),
    ("làm vỡ kính xe của người đi đường", "làm cháy rụi mái hiên của người hàng xóm"),
    ("làm vỡ kính xe của người đi đường", "làm vỡ kính xe của người đi đường, thiệt hại 150 triệu đồng"),
    ("làm vỡ kính xe của người đi đường", "làm vỡ kính xe của người đi đường, thiệt hại 2.000.000 đ"),
    ("làm vỡ kính xe của người đi đường", "làm vỡ kính xe của người đi đường, nhưng chưa rõ thiệt hại"),
    ("Khoa không lường trước", "Khoa thấy trước"),
    ("Khoa không lường trước chậu sẽ rơi", "Khoa thấy trước nhưng tin có thể ngăn chậu rơi"),
    ("Khoa không lường trước chậu sẽ rơi", "Khoa cố ý ném chậu dù biết chậu sẽ rơi"),
    ("phải và có thể thấy trước", "phải nhưng không thể thấy trước"),
    ("phải và có thể thấy trước", "có thể thấy trước"),
    ("Anh Khoa", "Theo một hợp đồng sửa chữa, anh Khoa"),
    ("Anh Khoa", "Vào năm 2013, anh Khoa"),
    ("Anh Khoa", "Ngày 01/10/2015, anh Khoa"),
    ("Anh Khoa", "Theo Bộ luật Dân sự năm 2005, anh Khoa"),
    ("Anh Khoa", "Theo Điều 584 BLDS 2015, anh Khoa"),
    ("Anh Khoa", "Theo BLHS 2015, anh Khoa"),
    ("Anh Khoa", "Theo Luật bảo vệ môi trường, anh Khoa"),
    ("Hãy phân tích", "Bão bất ngờ là sự kiện bất khả kháng. Hãy phân tích"),
    ("Hãy phân tích", "Có lỗi của người bị thiệt hại. Hãy phân tích"),
    ("Hãy phân tích", "Hãy định tội và phân tích"),
    ("Hãy phân tích", "Chưa xác định trách nhiệm. Hãy phân tích"),
    ("Chậu rơi làm vỡ", "Chậu rơi không phải nguyên nhân làm vỡ"),
    ("Chậu rơi làm vỡ", "Nếu chậu rơi làm vỡ"),
])
def test_ambiguous_or_different_legal_scope(old, new):
    assert not assess(CASE.replace(old, new))


@pytest.mark.parametrize("mode", [ArchetypeMode.QHPL_STRUCTURE, ArchetypeMode.FREE_CHAT, ArchetypeMode.TRUE_FALSE])
def test_only_vppl_elements_uses_specialized_filter(mode):
    assert not assess(CASE, mode=mode)
    ("kính xe của người đi đường", "kính xe của người đi đường, nhưng kính không hư hại"),
