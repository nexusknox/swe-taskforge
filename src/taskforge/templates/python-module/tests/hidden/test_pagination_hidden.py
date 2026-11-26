from __PACKAGE__.pagination import paginate

ITEMS = list(range(1, 11))  # 10 items


def test_partial_last_page():
    assert paginate(ITEMS, 4, 3) == [10], "page 4 of 10 items at 3 per page holds only item 10"


def test_page_past_end_is_empty():
    assert paginate(ITEMS, 5, 3) == []
