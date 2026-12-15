from origenerator.gui.one_change_per_fill import OneChangePerFill


def test_changes_during_a_fill_are_told_once_when_the_outermost_fill_ends():
    done = []
    once = OneChangePerFill(lambda: done.append("done"))

    with once.filling():
        with once.filling():
            once.changed()
            once.changed()
        assert done == []
        once.changed()

    assert done == ["done"]


def test_a_change_outside_a_fill_is_told_at_once():
    done = []

    OneChangePerFill(lambda: done.append("done")).changed()

    assert done == ["done"]


def test_a_fill_with_no_change_in_it_tells_nothing():
    done = []
    once = OneChangePerFill(lambda: done.append("done"))

    with once.filling():
        pass

    assert done == []


def test_a_fill_can_leave_its_one_telling_for_later():
    done, later = [], []
    once = OneChangePerFill(lambda: done.append("done"))

    with once.filling(then=later.append):
        once.changed()
    assert (done, len(later)) == ([], 1)
    later[0]()

    assert done == ["done"]
