from __future__ import annotations

import json

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QStyle, QStyleOptionViewItem
from shared_ui.colors import TEXT_PRIMARY
from shared_ui.icons import icon_pixmap

from origenerator import gallery
from origenerator.gallery.collection import TRASH_KEY, FolderCollection
from origenerator.gallery.orientations import LANDSCAPE, ORIENTATION_LABELS, PORTRAIT
from origenerator.gallery.tree import KeptFolders
from origenerator.gui import icons
from origenerator.gui.folder_tree import COUNT_ROLE, DROP_KEY_ROLE, RECENT_ROLE, TREE_KEY_ROLE
from origenerator.gui.gallery_tree import (
    GROUP_ROLE,
    PATH_SEPARATOR,
    GalleryTree,
    OrientationModel,
    PathStep,
)
from origenerator.gui.split_folder_tree import SplitFolderTree
from origenerator.item_orientation import base_of, orientation_key, orientation_of


def _row(prompt_id, workflow_name, params, filename):
    return {
        "prompt_id": prompt_id,
        "workflow_name": workflow_name,
        "workflow_version": "v1",
        "status": "completed",
        "source": "generated",
        "created_at": "2026-01-01",
        "params_json": json.dumps(params),
        "output_files": json.dumps([{"filename": filename, "subfolder": ""}]),
    }


def _image(prompt_id, prompt):
    return _row(prompt_id, "sdxl_t2i", {"positive_prompt": prompt, "steps": 30, "seed": 1},
                f"sdxl_t2i_{prompt_id}.png")


def _video(prompt_id, lora):
    return _row(prompt_id, "wan22_i2v",
                {"positive_prompt": "a slow turn", "seed": 1,
                 "unet_high": "example_high.safetensors", "unet_low": "example_low.safetensors",
                 "lora_high": f"{lora}_high.safetensors", "lora_low": f"{lora}_low.safetensors"},
                f"wan22_i2v_{prompt_id}.mp4")


def _folder_of_your_own(folder_id, name, holding=()):
    return gallery.CustomCollection(gallery.custom_collection_key(folder_id), name, list(holding),
                               folder_id=folder_id)


def _gallery_tree(qtbot, rows, collections_of_your_own=(), folder_meta=None):
    pane, tree, _model = _gathered_tree(qtbot, rows, lambda _model: collections_of_your_own,
                                        folder_meta)
    return pane, tree


def _gathered_tree(qtbot, rows, collections_of_your_own, folder_meta=None, recently_worked=()):
    model = gallery.build_gallery_tree(rows, folder_meta)
    pane = SplitFolderTree(GROUP_ROLE)
    qtbot.addWidget(pane)
    tree = GalleryTree(pane)
    tree.populate(
        [OrientationModel(LANDSCAPE, model, custom_collections=list(collections_of_your_own(model))),
         OrientationModel(PORTRAIT, [])],
        folder_meta=folder_meta, recently_worked=recently_worked)
    return pane, tree, model


def test_no_section_of_the_toc_is_the_main_one(qtbot):
    pane = SplitFolderTree(GROUP_ROLE)
    qtbot.addWidget(pane)

    pane.resize(300, 900)
    with qtbot.waitExposed(pane):
        pane.show()

    shares = {pane._splitter.widget(n).sizePolicy().verticalStretch()
              for n in range(pane._splitter.count())}
    shown = [size for size in pane._splitter.sizes() if size]

    no_main_one = (
        "equal sections, and equal shares of anything the pane gains or loses: no orientation is the "
        "main one, and the sizes are the user's to drag")
    assert max(shown) - min(shown) <= 1, no_main_one
    assert shares == {1}, no_main_one


def test_a_right_click_says_the_row_the_screen_position_and_the_section_it_landed_in(qtbot):
    pane, _tree = _gallery_tree(qtbot, [_image("i1", "scene one")])
    pane.resize(300, 900)
    with qtbot.waitExposed(pane):
        pane.show()
    asked = []
    pane.context_menu_requested.connect(lambda *request: asked.append(request))
    landscape, portrait = pane._trees[LANDSCAPE], pane._trees[PORTRAIT]
    row = landscape.topLevelItem(0)
    on_the_row = landscape.visualItemRect(row).center()
    empty_space = portrait.viewport().rect().center()

    landscape.customContextMenuRequested.emit(on_the_row)
    portrait.customContextMenuRequested.emit(empty_space)

    assert asked == [
        (row, landscape.viewport().mapToGlobal(on_the_row), LANDSCAPE),
        (None, portrait.viewport().mapToGlobal(empty_space), PORTRAIT)], (
        "the pane's coordinates are no one section's and empty space has no row to ask, so a "
        "right-click carries the row, a screen position and the section it landed in")


def _table_of_contents(qtbot, rows, collections_of_your_own=(), folder_meta=None):
    pane, _tree = _gallery_tree(qtbot, rows, collections_of_your_own, folder_meta)
    pane.resize(500, 1600)
    with qtbot.waitExposed(pane):
        pane.show()
    half = pane._trees[LANDSCAPE]
    half.expandAll()
    return half


def _rows_by_depth(half):
    def walk(item, depth):
        yield depth, item
        for i in range(item.childCount()):
            yield from walk(item.child(i), depth + 1)

    root = half.invisibleRootItem()
    return [pair for i in range(root.childCount()) for pair in walk(root.child(i), 0)]


def _laid_out(half, item, element):
    index = half.indexFromItem(item)
    option = QStyleOptionViewItem()
    half.initViewItemOption(option)
    option.rect = half.visualRect(index)
    half.itemDelegate().initStyleOption(option, index)
    return half.style().subElementRect(element, option, half)


def _mark_left(half, item) -> int:
    return _laid_out(half, item, QStyle.SubElement.SE_ItemViewItemDecoration).left()


def _name_left(half, item) -> int:
    return _laid_out(half, item, QStyle.SubElement.SE_ItemViewItemText).left()


def test_every_row_of_a_level_wears_its_mark_in_one_column_and_its_name_in_the_next(qtbot):
    half = _table_of_contents(qtbot, [_image("i1", "a cat"), _video("v1", "style_a")],
                              [_folder_of_your_own(1, "Keepers")])
    marks, names = {}, {}

    for depth, item in _rows_by_depth(half):
        assert not item.icon(0).isNull(), item.text(0)
        marks.setdefault(depth, set()).add(_mark_left(half, item))
        names.setdefault(depth, set()).add(_name_left(half, item))

    assert sorted(marks) == [0, 1, 2, 3, 4, 5, 6]
    assert all(len(lefts) == 1 for lefts in marks.values()), marks
    assert all(len(lefts) == 1 for lefts in names.values()), names


def _wears(item, mark: str) -> bool:
    drawn = item.icon(0).pixmap(QSize(48, 48)).toImage()
    return drawn == icon_pixmap(mark, 48, TEXT_PRIMARY).toImage()


def test_all_wears_the_database_and_holds_no_all_of_its_own(qtbot):
    half = _table_of_contents(qtbot, [_image("i1", "a cat")])
    (all_row,) = [half.topLevelItem(i) for i in range(half.topLevelItemCount())]

    assert (all_row.text(0), all_row.child(0).text(0)) == ("All", "Favorites")
    assert _wears(all_row, "database")


def _children(item):
    return [item.child(i) for i in range(item.childCount())]


_COLLECTIONS = ["Favorites", "Enhanced", "Populating", "Experiments", "Trash"]
_A_FOLDERS_COLLECTIONS = [name for name in _COLLECTIONS if name != "Populating"]


def _leads_with(folder, collections) -> bool:
    *rows, _first_folder = _children(folder)[:len(collections) + 1]
    return ([row.text(0) for row in rows] == collections
            and all(row.data(0, GROUP_ROLE) is None for row in rows))


def test_all_leads_with_its_four_collections_then_images_then_videos_and_no_all_inside_it(qtbot):
    half = _table_of_contents(qtbot, [_video("v1", "style_a"), _image("i1", "a cat")])
    (all_row,) = [half.topLevelItem(i) for i in range(half.topLevelItemCount())]

    assert [row.text(0) for row in _children(all_row)] == [*_COLLECTIONS, "Images", "Videos"]
    assert _leads_with(all_row, _COLLECTIONS)


def test_images_and_videos_each_lead_with_the_four_then_their_workflows(qtbot):
    half = _table_of_contents(qtbot, [_video("v1", "style_a"), _image("i1", "a cat")])
    (all_row,) = [half.topLevelItem(i) for i in range(half.topLevelItemCount())]
    images, videos = _children(all_row)[len(_COLLECTIONS):]
    assert "Populating" in [row.text(0) for row in _children(all_row)], (
        "one Populating, at the very top, holds every folder's populating items")

    for kind in (images, videos):
        assert _leads_with(kind, _A_FOLDERS_COLLECTIONS)
        assert [isinstance(row.data(0, GROUP_ROLE), gallery.WorkflowGroup)
                for row in _children(kind)[len(_A_FOLDERS_COLLECTIONS):]] == [True]


def test_enhanced_wears_the_plus_an_enhanced_image_wears_and_says_what_it_holds(qtbot):
    half = _table_of_contents(qtbot, [_image("i1", "a cat")])
    (all_row,) = [half.topLevelItem(i) for i in range(half.topLevelItemCount())]
    (enhanced,) = [row for row in _children(all_row) if row.text(0) == "Enhanced"]
    size = QSize(48, 48)

    assert enhanced.icon(0).pixmap(size).toImage() == icons.enhance_icon().pixmap(size).toImage()
    assert enhanced.toolTip(0) == "Your enhanced items"


def test_every_folder_of_folders_leads_with_an_enhanced_whether_it_holds_images_or_videos(qtbot):
    half = _table_of_contents(qtbot, [_video("v1", "style_a"), _image("i1", "a cat")])
    folders = [item for _depth, item in _rows_by_depth(half)
               if item.data(0, GROUP_ROLE) is not None
               and not isinstance(item.data(0, GROUP_ROLE), gallery.SettingsGroup)]
    kinds_seen = set()

    for folder in folders:
        collections = [row.text(0) for row in _children(folder)
                       if row.data(0, GROUP_ROLE) is None]
        inside_videos = base_of(folder.data(0, TREE_KEY_ROLE)).startswith("video")
        assert "Enhanced" in collections, folder.text(0)
        kinds_seen.add(inside_videos)
    assert kinds_seen == {True, False}


def test_images_wear_the_photo_and_videos_the_play_mark_and_say_which_they_are(qtbot):
    half = _table_of_contents(qtbot, [_video("v1", "style_a"), _image("i1", "a cat")])
    (all_row,) = [half.topLevelItem(i) for i in range(half.topLevelItemCount())]
    *_collections, images, videos = _children(all_row)

    assert _wears(images, "photo")
    assert images.toolTip(0) == "Images"
    assert _wears(videos, "play")
    assert videos.toolTip(0) == "Videos"


def test_a_kind_folder_given_a_name_still_says_which_kind_it_holds(qtbot):
    half = _table_of_contents(qtbot, [_image("i1", "a cat")],
                              folder_meta={"image": {"custom_name": "Stills"}})
    (all_row,) = [half.topLevelItem(i) for i in range(half.topLevelItemCount())]
    *_collections, images = _children(all_row)

    assert (images.text(0), images.toolTip(0)) == ("Stills", "Stills · Images")


def _folders_holding(half, workflow_name):
    return [item for _depth, item in _rows_by_depth(half)
            if isinstance(group := item.data(0, GROUP_ROLE), gallery.SettingsGroup)
            and group.rows[0]["workflow_name"] == workflow_name]


def test_a_folder_of_images_wears_the_photo_and_a_folder_of_videos_the_play_mark(qtbot):
    half = _table_of_contents(qtbot, [_image("i1", "a cat"), _video("v1", "style_a")])
    (images,) = _folders_holding(half, "sdxl_t2i")
    (videos,) = _folders_holding(half, "wan22_i2v")

    assert _wears(images, "photo")
    assert _wears(videos, "play")


def _first_frame(prompt_id):
    return _row(prompt_id, "wan22_i2v", {"positive_prompt": "a slow turn", "seed": 1},
                f"renamed_{prompt_id}.png")


def _rows_down_to(row):
    held_by = []
    while row is not None:
        held_by.append(row)
        row = row.parent()
    return held_by[::-1]


def test_a_rows_path_steps_from_its_side_down_through_every_row_holding_it(qtbot):
    _pane, tree, _model = _gathered_tree(
        qtbot, [_image("i1", "a cat"), _video("v1", "style_a"), _first_frame("f1")],
        _keepers_holding_the_images)

    for key, row in tree.item_by_key.items():
        orientation, *steps = tree.path_steps(row)
        assert orientation == PathStep(ORIENTATION_LABELS[orientation_of(key)], None), (
            "the orientation leads the path because a folder's label alone would not say which of the "
            "two copies of it the user is standing in, and it comes from the row's own key, "
            "each half being a tree of its own")
        assert [step.key for step in steps] == [
            held.data(0, TREE_KEY_ROLE) for held in _rows_down_to(row)]
        assert tree.folder_path(row) == PATH_SEPARATOR.join(
            step.name for step in (orientation, *steps))


def _drawn_down(row):
    return [row.text(0), [_drawn_down(child) for child in _children(row)]]


def _keepers_holding_the_images(model):
    return [_folder_of_your_own(1, "Keepers", [model[0]])]


def test_a_folder_of_your_own_shows_the_folders_it_holds_as_they_show_in_their_own_place(qtbot):
    pane, _tree, model = _gathered_tree(qtbot, [_image("i1", "a cat"), _image("i2", "a dog")],
                                       _keepers_holding_the_images)
    keepers = pane._trees[LANDSCAPE].topLevelItem(0)
    all_row = pane._trees[LANDSCAPE].topLevelItem(1)
    images = next(row for row in _children(all_row) if row.data(0, GROUP_ROLE) is model[0])

    assert [_drawn_down(row) for row in _children(keepers)] == [_drawn_down(images)]


def test_every_row_inside_a_folder_of_your_own_has_a_key_of_its_own_naming_its_folder(qtbot):
    pane, tree, _model = _gathered_tree(qtbot, [_image("i1", "a cat"), _image("i2", "a dog")],
                                        _keepers_holding_the_images)
    rows = [row for _depth, row in _rows_by_depth(pane._trees[LANDSCAPE])]
    keys = [row.data(0, TREE_KEY_ROLE) for row in rows]

    assert len(set(keys)) == len(keys)
    assert all(tree.item_by_key[key] is row for key, row in zip(keys, rows, strict=True))
    assert all(orientation_of(key) == LANDSCAPE for key in keys), (
        "the key rides the row itself and carries its orientation, because no row above it names the "
        "orientation: each half is a tree of its own")
    assert all(base_of(key) == row.data(0, GROUP_ROLE).key
               for key, row in zip(keys, rows, strict=True) if row.data(0, GROUP_ROLE) is not None)


def test_an_item_belongs_to_its_folder_in_its_own_place_not_to_a_copy_of_it(qtbot):
    _pane, tree, _model = _gathered_tree(qtbot, [_image("i1", "a cat")],
                                         _keepers_holding_the_images)

    assert tree.folder_path(tree.leaf_by_id["i1"]).startswith("Landscape  \u203a  All  \u203a  ")


def _outer_holding_inner_holding_the_images(model):
    inner = _folder_of_your_own(2, "Inner", [model[0]])
    return gallery.outermost([_folder_of_your_own(1, "Outer", [inner]), inner])


def test_a_folder_of_your_own_inside_another_shows_under_it_with_what_it_holds(qtbot):
    pane, _tree, model = _gathered_tree(qtbot, [_image("i1", "a cat")],
                                        _outer_holding_inner_holding_the_images)
    half = pane._trees[LANDSCAPE]
    outer, all_row = (half.topLevelItem(i) for i in range(half.topLevelItemCount()))
    (inner,) = _children(outer)
    images = next(row for row in _children(all_row) if row.data(0, GROUP_ROLE) is model[0])

    assert [_drawn_down(row) for row in _children(inner)] == [_drawn_down(images)]
    assert inner.data(0, DROP_KEY_ROLE) == gallery.custom_collection_key(2)


def test_a_folder_drawn_again_inside_a_folder_of_your_own_is_found_first_in_its_own_place(qtbot):
    _pane, tree, model = _gathered_tree(qtbot, [_image("i1", "a cat")],
                                        _keepers_holding_the_images)
    own, again = tree.keys_for_folder(model[0].key)

    assert tree.folder_path(tree.item_by_key[own]) == "Landscape  \u203a  All  \u203a  Images"
    assert tree.folder_path(tree.item_by_key[again]) == "Landscape  \u203a  Keepers  \u203a  Images"


def test_a_folder_worked_in_lately_wears_its_mark_inside_a_folder_of_your_own_too(qtbot):
    rows = [_image("i1", "a cat")]
    leaf_key = gallery.settings_folder_key(rows[0], {})
    _pane, tree, _model = _gathered_tree(qtbot, rows, _keepers_holding_the_images,
                                         recently_worked=[(LANDSCAPE, leaf_key)])

    marked = [tree.folder_path(row) for row in tree.item_by_key.values()
              if row.data(0, RECENT_ROLE)]
    assert [path.split("  \u203a  ")[1] for path in marked] == ["All", "Keepers"]


def test_a_folder_left_open_inside_a_folder_of_your_own_is_open_again_after_a_rebuild(qtbot):
    _pane, tree, model = _gathered_tree(qtbot, [_image("i1", "a cat")],
                                       _keepers_holding_the_images)
    own, again = tree.keys_for_folder(model[0].key)
    tree.item_by_key[again].setExpanded(True)

    tree.populate([OrientationModel(LANDSCAPE, model, custom_collections=_keepers_holding_the_images(model)),
                   OrientationModel(PORTRAIT, [])])

    assert tree.item_by_key[again].isExpanded()
    assert not tree.item_by_key[own].isExpanded()


def test_all_opens_on_the_first_build_and_stays_shut_once_the_user_shuts_it(qtbot):
    _pane, tree, model = _gathered_tree(qtbot, [_image("i1", "a cat")], lambda _model: ())
    [all_row] = [tree.item_by_key[key] for key in tree.keys_for_folder(gallery.ALL_KEY)
                 if base_of(key) == gallery.ALL_KEY and orientation_of(key) == LANDSCAPE]
    assert all_row.isExpanded()

    all_key = all_row.data(0, TREE_KEY_ROLE)
    all_row.setExpanded(False)
    tree.populate([OrientationModel(LANDSCAPE, model), OrientationModel(PORTRAIT, [])])

    assert not tree.item_by_key[all_key].isExpanded()


def _drawn_twice(qtbot, before_rows, after_rows, *, counts=None, recently_worked=()):
    kept = KeptFolders()
    pane = SplitFolderTree(GROUP_ROLE)
    qtbot.addWidget(pane)
    tree = GalleryTree(pane)
    tree.populate([OrientationModel(LANDSCAPE, gallery.build_gallery_tree(before_rows, kept=kept))])
    drawn = dict(tree.item_by_key)
    again = gallery.build_gallery_tree(after_rows, kept=KeptFolders(kept))
    tree.populate([OrientationModel(LANDSCAPE, again,
                              collection_counts=counts or {})],
                  recently_worked=recently_worked)
    return tree, drawn


_STILLS = orientation_key("image/sdxl_t2i", LANDSCAPE)
_CLIPS = orientation_key("video/wan22_i2v", LANDSCAPE)


def test_a_redraw_keeps_the_rows_of_every_workflow_folder_the_change_did_not_touch(qtbot):
    still, clip = _image("i1", "scene one"), _video("v1", "alpha")

    tree, drawn = _drawn_twice(qtbot, [still, clip], [still, _video("v1", "beta")])

    assert tree.item_by_key[_STILLS] is drawn[_STILLS]
    assert tree.item_by_key[_CLIPS] is drawn[_CLIPS]
    assert tree.leaf_by_id["v1"].parent() is not None
    kept_inside = [key for key in drawn if key.startswith("image/sdxl_t2i")]
    assert all(tree.item_by_key[key] is drawn[key] for key in kept_inside)
    assert tree.item_by_key[_STILLS].parent() is tree.item_by_key[orientation_key("image", LANDSCAPE)]
    assert tree.leaf_by_id["i1"].treeWidget() is not None


def test_a_kept_folders_counts_and_recent_mark_are_brought_up_to_date(qtbot):
    still, clip = _image("i1", "scene one"), _video("v1", "alpha")
    trash_here = FolderCollection(TRASH_KEY, "image/sdxl_t2i").key

    tree, drawn = _drawn_twice(qtbot, [still, clip], [still, _video("v1", "beta")],
                               counts={trash_here: 3},
                               recently_worked=[(LANDSCAPE, "image/sdxl_t2i")])

    assert tree.item_by_key[_STILLS] is drawn[_STILLS]
    assert tree.item_by_key[orientation_key(trash_here, LANDSCAPE)].data(0, COUNT_ROLE) == 3
    assert tree.item_by_key[_STILLS].data(0, RECENT_ROLE)


def test_one_folder_picked_on_both_orientations_stays_two_folders(qtbot):
    model = gallery.build_gallery_tree([_image("g1", "a fox in the snow")])
    pane = SplitFolderTree(GROUP_ROLE)
    qtbot.addWidget(pane)
    GalleryTree(pane).populate([OrientationModel(LANDSCAPE, model), OrientationModel(PORTRAIT, model)])

    picked = [next(item for _depth, item in _rows_by_depth(pane._trees[orientation])
                   if isinstance(item.data(0, GROUP_ROLE), gallery.SettingsGroup))
              for orientation in (LANDSCAPE, PORTRAIT)]
    for row in picked:
        row.setSelected(True)
    folder = picked[0].data(0, GROUP_ROLE).key

    assert sorted(pane.selected_folder_keys()) == sorted(
        orientation_key(folder, orientation) for orientation in (LANDSCAPE, PORTRAIT)), (
        "a row's key carries the orientation it is drawn on, so a pick across both orientations stays two "
        "folders")


def test_a_redraw_keeps_the_rows_of_every_folder_inside_a_touched_workflow_it_did_not_touch(
        qtbot):
    def stepped(prompt_id, steps):
        return _row(prompt_id, "sdxl_t2i", {"positive_prompt": "scene one", "steps": steps,
                                            "seed": 1}, f"sdxl_t2i_{prompt_id}.png")
    alpha, beta = stepped("i1", 20), stepped("i2", 30)
    kept = KeptFolders()
    pane = SplitFolderTree(GROUP_ROLE)
    qtbot.addWidget(pane)
    tree = GalleryTree(pane)
    tree.populate([OrientationModel(LANDSCAPE, gallery.build_gallery_tree([alpha, beta], kept=kept))])
    beta_before, alpha_before = tree.leaf_by_id["i2"], tree.leaf_by_id["i1"]
    beta_key = beta_before.data(0, TREE_KEY_ROLE)

    again = gallery.build_gallery_tree([alpha, beta, stepped("i3", 20)], kept=KeptFolders(kept))
    tree.populate([OrientationModel(LANDSCAPE, again)])

    assert tree.leaf_by_id["i2"] is beta_before
    assert tree.item_by_key[beta_key] is beta_before
    assert tree.leaf_by_id["i1"] is alpha_before
    assert tree.leaf_by_id["i3"] is tree.leaf_by_id["i1"]
    assert beta_before.treeWidget() is not None


def test_folders_kept_whole_at_one_redraw_are_still_kept_at_the_next():
    def stepped(prompt_id, steps):
        return _row(prompt_id, "sdxl_t2i", {"positive_prompt": "scene one", "steps": steps,
                                            "seed": 1}, f"sdxl_t2i_{prompt_id}.png")
    alpha, beta = stepped("i1", 20), stepped("i2", 30)
    first = KeptFolders()
    drawn = gallery.build_gallery_tree([alpha, beta], kept=first)
    untouched = KeptFolders(first)
    gallery.build_gallery_tree([alpha, beta], kept=untouched)

    again = gallery.build_gallery_tree([alpha, beta, stepped("i3", 20)],
                                       kept=KeptFolders(untouched))

    def holding(model, prompt_id):
        return [group for group in _folders(model).values()
                if isinstance(group, gallery.SettingsGroup)
                and [row["prompt_id"] for row in group.rows] == [prompt_id]]
    assert holding(drawn, "i2")
    assert all(now is before for now, before in
               zip(holding(again, "i2"), holding(drawn, "i2"), strict=True))


def _folders(model) -> dict:
    found = {}

    def walk(groups):
        for group in groups:
            found[group.key] = group
            walk(gallery.child_groups(group))
    walk(model)
    return found


def _videos_folders(model) -> dict:
    return {key: group for key, group in _folders(model).items() if key.startswith("video/")}


def test_a_new_image_keeps_the_folders_of_videos_made_from_other_images():
    first = _image("i1", "scene one")
    animated = _row("v1", "wan22_i2v",
                    {"positive_prompt": "a slow turn", "seed": 1,
                     "input_image": "sdxl_t2i_i1.png"}, "wan22_i2v_v1.mp4")
    before = [first, animated]
    index = gallery.start_frame_index(before)
    kept = KeptFolders()
    drawn = gallery.build_gallery_tree(before, image_index=index, kept=kept)
    added = _image("i2", "scene two")
    index_after = {**index, **gallery.start_frame_index([added])}

    again = gallery.build_gallery_tree([*before, added], image_index=index_after,
                                       kept=KeptFolders(kept))

    videos_before, videos_after = _videos_folders(drawn), _videos_folders(again)
    assert videos_before
    assert all(videos_after[key] is group for key, group in videos_before.items())


def test_a_redraw_changes_the_rows_of_the_folders_it_touched_in_place(qtbot):
    def stepped(prompt_id, steps):
        return _row(prompt_id, "sdxl_t2i", {"positive_prompt": "scene one", "steps": steps,
                                            "seed": 1}, f"sdxl_t2i_{prompt_id}.png")
    alpha, beta = stepped("i1", 20), stepped("i2", 30)
    kept = KeptFolders()
    pane = SplitFolderTree(GROUP_ROLE)
    qtbot.addWidget(pane)
    tree = GalleryTree(pane)
    tree.populate([OrientationModel(LANDSCAPE, gallery.build_gallery_tree([alpha, beta], kept=kept))])
    drawn = dict(tree.item_by_key)
    alpha_row = tree.leaf_by_id["i1"]

    again = gallery.build_gallery_tree([alpha, beta, stepped("i3", 20)], kept=KeptFolders(kept))
    tree.populate([OrientationModel(LANDSCAPE, again)])

    assert all(tree.item_by_key[key] is item for key, item in drawn.items()), (
        "a row the change touched is brought up to date where it is, never drawn again")
    assert tree.leaf_by_id["i3"] is alpha_row
    assert alpha_row.data(0, COUNT_ROLE) == 2
