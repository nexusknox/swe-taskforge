import pytest

from __PACKAGE__.pagination import paginate

ITEMS = list(range(1, 11))  # 10 items


def test_first_page():
    assert paginate(ITEMS, 1, 3) == [1, 2, 3]


def test_second_page():
    assert paginate(ITEMS, 2, 3) == [4, 5, 6], "page 2 must start right after page 1 ends"


@pytest.mark.parametrize("page,per_page", [(0, 3), (1, 0), (-1, 5)])
def test_rejects_invalid_arguments(page, per_page):
    with pytest.raises(ValueError):
        paginate(ITEMS, page, per_page)
