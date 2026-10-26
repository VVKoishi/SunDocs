import json

from sundocs.navigation import apply_navigation, build_tabs, nav_menu

SPEC_TREE = [
    "guides/index.mdx",
    "guides/入门/安装.mdx",
    "guides/入门/配置.mdx",
    "guides/进阶/index.mdx",
    "guides/进阶/缓存.mdx",
    "guides/进阶/部署/docker.mdx",
    "guides/进阶/部署/裸机.mdx",
    "index.mdx",
]


def test_spec_example_all_folders_are_collapsible_groups():
    tabs, warnings = build_tabs(SPEC_TREE, ["guides"])
    assert warnings == []
    assert tabs == [
        {
            "tab": "guides",
            "pages": [
                "guides/index",
                {"group": "入门", "pages": ["guides/入门/安装", "guides/入门/配置"]},
                {
                    "group": "进阶",
                    "pages": [
                        "guides/进阶/index",
                        "guides/进阶/缓存",
                        {"group": "部署", "pages": ["guides/进阶/部署/docker", "guides/进阶/部署/裸机"]},
                    ],
                },
            ],
        }
    ]


def test_sorted_by_plain_name_with_index_first_and_prefix_untouched():
    paths = ["t/g/b.md", "t/g/10-x.md", "t/g/2-y.md", "t/g/A.md", "t/g/index.md", "t/g/c/z.md"]
    tabs, _ = build_tabs(paths, ["t"])
    assert tabs[0]["pages"][0]["pages"] == [
        "t/g/index", "t/g/10-x", "t/g/2-y", "t/g/A", "t/g/b", {"group": "c", "pages": ["t/g/c/z"]},
    ]


def test_prefixed_folders_keep_their_names():
    tabs, _ = build_tabs(["t/02-b/x.md", "t/01-a/y.md"], ["t"])
    assert [g["group"] for g in tabs[0]["pages"]] == ["01-a", "02-b"]


def test_tab_order_follows_config_and_multilevel_paths():
    tabs, _ = build_tabs(["a/x.md", "api/v2/guide/y.md"], ["api/v2", "a"])
    assert [t["tab"] for t in tabs] == ["v2", "a"]
    assert tabs[0]["pages"] == [{"group": "guide", "pages": ["api/v2/guide/y"]}]
    assert tabs[1]["pages"] == ["a/x"]


def test_prefixed_tab_folder_and_path_normalisation():
    tabs, warnings = build_tabs(["01-guides/a.md", "x/y/b.md"], ["01-guides/", "x\\y"])
    assert warnings == []
    assert [t["tab"] for t in tabs] == ["01-guides", "y"]


def test_same_stem_md_and_mdx_listed_once():
    tabs, _ = build_tabs(["t/a.md", "t/a.mdx"], ["t"])
    assert tabs[0]["pages"] == ["t/a"]


def test_missing_empty_and_illegal_dirs_are_skipped_with_warning():
    tabs, warnings = build_tabs(["t/a.md", "e/readme.txt"], ["t", "nope", "e", "../x", "C:/x", ""])
    assert [t["tab"] for t in tabs] == ["t"]
    assert len(warnings) == 5 and all(isinstance(w, str) for w in warnings)


DOCS_TREE = [
    "index.mdx",
    "notes/plans/a.md",
    "notes/plans/b.md",
    "notes/specs/c.md",
]


def test_root_tab_has_no_group_named_after_itself_and_folds_empty_parents():
    tabs, warnings = build_tabs(DOCS_TREE, ["."], root_name="docs")
    assert warnings == []
    assert tabs == [
        {
            "tab": "docs",
            "pages": [
                "index",
                {"group": "notes/plans", "pages": ["notes/plans/a", "notes/plans/b"]},
                {"group": "notes/specs", "pages": ["notes/specs/c"]},
            ],
        }
    ]


def test_new_sibling_folder_is_picked_up_without_config_change():
    tabs, _ = build_tabs([*DOCS_TREE, "notes2/d.md"], ["."], root_name="docs")
    names = [p["group"] for p in tabs[0]["pages"] if isinstance(p, dict)]
    assert names == ["notes/plans", "notes/specs", "notes2"]


def test_path_prefix_is_added_to_page_paths_only():
    tabs, warnings = build_tabs(
        DOCS_TREE, [{"path": ".", "name": "Team Docs"}], root_name="docs", path_prefix="Team_Docs"
    )
    assert warnings == []
    assert tabs[0]["tab"] == "Team Docs"
    assert tabs[0]["pages"][0] == "Team_Docs/index"
    assert tabs[0]["pages"][1]["pages"] == ["Team_Docs/notes/plans/a", "Team_Docs/notes/plans/b"]
    assert nav_menu({"tabs": tabs})[0]["items"][0]["href"].startswith("/Team_Docs/")


def test_alias_replaces_display_name_only():
    tabs, warnings = build_tabs(DOCS_TREE, [{"path": ".", "name": "Handbook"}, {"path": "notes", "name": "能力"}], root_name="docs")
    assert warnings == []
    assert [t["tab"] for t in tabs] == ["Handbook", "能力"]
    assert tabs[0]["pages"][0] == "index"
    assert [g["group"] for g in tabs[1]["pages"]] == ["plans", "specs"]


def test_folding_applies_at_every_level():
    paths = ["t/g/a.md", "t/g/m/n/b.md", "t/g/m/o/c.md", "t/p/q/r/d.md"]
    tabs, _ = build_tabs(paths, ["t"])
    groups = {g["group"]: g for g in tabs[0]["pages"]}
    assert list(groups) == ["g", "p/q/r"]
    assert groups["g"]["pages"] == [
        "t/g/a",
        {"group": "m/n", "pages": ["t/g/m/n/b"]},
        {"group": "m/o", "pages": ["t/g/m/o/c"]},
    ]
    assert groups["p/q/r"] == {"group": "p/q/r", "pages": ["t/p/q/r/d"]}


def test_root_tab_without_pages_warns():
    tabs, warnings = build_tabs(["x.txt"], ["."])
    assert tabs == [] and len(warnings) == 1


def test_bad_tab_entries_are_skipped_with_warning():
    tabs, warnings = build_tabs(["t/a.md"], ["t", {"name": "x"}, {"path": 1}, 5])
    assert [t["tab"] for t in tabs] == ["t"]
    assert len(warnings) == 3


def test_nav_menu_lists_top_level_folders_with_first_page_and_count():
    tabs, _ = build_tabs(SPEC_TREE + ["guides/进阶/部署/a.mdx"], ["guides"])
    menu = nav_menu({"tabs": tabs})
    assert menu == [
        {
            "tab": "guides",
            "items": [
                {
                    "name": "入门",
                    "description": "2 个页面",
                    "href": "/guides/%E5%85%A5%E9%97%A8/%E5%AE%89%E8%A3%85",
                    "pages": ["guides/入门/安装", "guides/入门/配置"],
                },
                {
                    "name": "进阶",
                    "description": "5 个页面",
                    "href": "/guides/%E8%BF%9B%E9%98%B6",
                    "pages": [
                        "guides/进阶/index",
                        "guides/进阶/缓存",
                        "guides/进阶/部署/a",
                        "guides/进阶/部署/docker",
                        "guides/进阶/部署/裸机",
                    ],
                },
            ],
        }
    ]


def test_nav_menu_skips_tabs_with_fewer_than_two_folders_and_bad_input():
    tabs, _ = build_tabs(["t/g/a.md", "u/a.md", "u/b.md"], ["t", "u"])
    assert nav_menu({"tabs": tabs}) == []
    assert nav_menu({}) == [] and nav_menu(None) == [] and nav_menu({"tabs": "x"}) == []


def test_nav_menu_descends_into_nested_group_for_first_page():
    tabs, _ = build_tabs(["t/a/m/z.md", "t/a/m/y.md", "t/b/x.md"], ["t"])
    menu = nav_menu({"tabs": tabs})
    assert menu[0]["items"][0]["href"] == "/t/a/m/y"


def write(tmp_path, data, bom=False):
    text = json.dumps(data, ensure_ascii=False)
    (tmp_path / "docs.json").write_text(("\ufeff" if bom else "") + text, encoding="utf-8")


def read(tmp_path):
    return json.loads((tmp_path / "docs.json").read_text(encoding="utf-8"))


def test_replaces_navigation_and_drops_sundocs_key(tmp_path):
    write(tmp_path, {"name": "x", "navigation": {"groups": []}, "sundocs": {"tabs": ["t"]}}, bom=True)
    assert apply_navigation(tmp_path, ["t/a.md"]) == []
    data = read(tmp_path)
    assert "sundocs" not in data and data["name"] == "x"
    assert data["navigation"] == {"tabs": [{"tab": "t", "pages": ["t/a"]}]}


def test_root_name_and_alias_come_through_apply(tmp_path):
    write(tmp_path, {"navigation": {"groups": []}, "sundocs": {"tabs": [{"path": ".", "name": "Handbook"}, "."]}})
    assert apply_navigation(tmp_path, ["a.md", "b/c.md"], root_name="docs") == []
    assert [t["tab"] for t in read(tmp_path)["navigation"]["tabs"]] == ["Handbook", "docs"]


def test_without_sundocs_key_file_is_untouched(tmp_path):
    raw = '{ "navigation": {"groups": []} }\n'
    (tmp_path / "docs.json").write_text(raw, encoding="utf-8")
    assert apply_navigation(tmp_path, ["a.md"]) == []
    assert (tmp_path / "docs.json").read_text(encoding="utf-8") == raw


def test_missing_or_invalid_json_warns_and_leaves_file(tmp_path):
    assert len(apply_navigation(tmp_path, [])) == 1
    (tmp_path / "docs.json").write_text("{bad", encoding="utf-8")
    assert len(apply_navigation(tmp_path, [])) == 1
    assert (tmp_path / "docs.json").read_text(encoding="utf-8") == "{bad"


def test_invalid_config_drops_key_keeps_navigation(tmp_path):
    for bad in ["x", {"tabs": "t"}, {"tabs": [1]}]:
        write(tmp_path, {"navigation": {"groups": []}, "sundocs": bad})
        assert apply_navigation(tmp_path, ["t/a.md"])
        assert read(tmp_path) == {"navigation": {"groups": []}}


def test_all_tabs_skipped_keeps_navigation(tmp_path):
    write(tmp_path, {"navigation": {"groups": []}, "sundocs": {"tabs": ["nope"]}})
    assert apply_navigation(tmp_path, ["a.md"])
    assert read(tmp_path) == {"navigation": {"groups": []}}
