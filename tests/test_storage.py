"""Smoke tests for app.storage (task 1.2)."""
import time


class TestStorageCRUD:
    def test_create_returns_record_with_fields(self, tmp_db):
        rec = tmp_db.create(prompt="做一个番茄钟", analysis="{}", plan="{}", html="<html></html>")
        assert rec["uuid"]
        assert rec["title"]
        assert rec["prompt"] == "做一个番茄钟"
        assert rec["html"] == "<html></html>"
        assert rec["created_at"]

    def test_get_returns_created_record(self, tmp_db):
        rec = tmp_db.create(prompt="p", analysis="{}", plan="{}", html="<h1>x</h1>")
        got = tmp_db.get(rec["uuid"])
        assert got["uuid"] == rec["uuid"]
        assert got["html"] == "<h1>x</h1>"

    def test_get_missing_returns_none(self, tmp_db):
        assert tmp_db.get("no-such-uuid") is None

    def test_list_orders_by_created_desc(self, tmp_db):
        a = tmp_db.create(prompt="a", analysis="{}", plan="{}", html="a")
        time.sleep(0.05)  # distinct timestamps
        b = tmp_db.create(prompt="b", analysis="{}", plan="{}", html="b")
        items = tmp_db.list_all()
        assert [i["uuid"] for i in items] == [b["uuid"], a["uuid"]]

    def test_remove_deletes_record(self, tmp_db):
        rec = tmp_db.create(prompt="p", analysis="{}", plan="{}", html="x")
        assert tmp_db.remove(rec["uuid"]) is True
        assert tmp_db.get(rec["uuid"]) is None
        assert tmp_db.remove(rec["uuid"]) is False

    def test_parent_id_persists(self, tmp_db):
        parent = tmp_db.create(prompt="v1", analysis="{}", plan="{}", html="v1")
        child = tmp_db.create(prompt="v2", analysis="{}", plan="{}", html="v2", parent_id=parent["uuid"])
        got = tmp_db.get(child["uuid"])
        assert got["parent_id"] == parent["uuid"]

    def test_persistence_across_restart(self, tmp_path):
        """写入后用全新 Storage 实例（模拟进程重启）读出。"""
        from app.storage import Storage

        db_path = tmp_path / "restart.db"
        s1 = Storage(db_path)
        rec = s1.create(prompt="persist me", analysis="{}", plan="{}", html="<p>hi</p>")
        s2 = Storage(db_path)
        got = s2.get(rec["uuid"])
        assert got is not None
        assert got["prompt"] == "persist me"

    def test_list_omits_html_for_lightness(self, tmp_db):
        """列表接口不应携带完整源码（前端列表只需要摘要）。"""
        tmp_db.create(prompt="p", analysis="{}", plan="{}", html="<html><body>big</body></html>")
        items = tmp_db.list_all()
        assert "html" not in items[0]
        assert "analysis" not in items[0]
        assert "plan" not in items[0]
