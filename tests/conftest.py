"""Shared test fixtures for the atoms_demo test suite."""
import sys
from pathlib import Path

import pytest

# Make the project root importable regardless of where pytest runs from
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture
def tmp_db(tmp_path):
    """Return a Storage instance backed by a throwaway database file."""
    from app.storage import Storage

    return Storage(tmp_path / "test_apps.db")


@pytest.fixture
def sample_analysis():
    return {
        "title": "待办清单",
        "features": ["添加待办", "勾选完成", "删除待办"],
        "dataEntities": [
            {"name": "todo", "description": "待办条目列表", "fields": ["text", "done"]},
        ],
    }


@pytest.fixture
def sample_plan():
    return {
        "pages": [
            {"name": "主页", "description": "单一页面：输入框 + 待办列表 + 统计"},
        ],
        "storageKeys": [
            {"entity": "todo", "key": "todos", "structure": "Array<{text: string, done: boolean}>"},
        ],
        "interactions": [
            {"action": "输入待办并回车", "effect": "写入 todos 数组并刷新列表"},
        ],
        "designNotes": "简洁卡片式布局，完成态划线",
    }


@pytest.fixture
def sample_html():
    return (
        "<!DOCTYPE html><html><head><title>Todo</title></head>"
        "<body><h1>待办清单</h1>"
        "<input id=\"inp\"/><button onclick=\"add()\">添加</button>"
        "<ul id=\"list\"></ul><script>"
        "function add(){var s=window.__appStore;var t=s.get('todos')||[];"
        "t.push({text:document.getElementById('inp').value,done:false});"
        "s.set('todos',t);}</script></body></html>"
    )
