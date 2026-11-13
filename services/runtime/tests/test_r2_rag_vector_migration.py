"""An existing keyword document survives the optional vector-index migration."""

from uuid import uuid4

from alembic import command
from sqlalchemy import create_engine, text

from runtime.state import db


def test_upgrade_0020_preserves_keyword_document(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "legacy-rag.db"))
    config = db.alembic_config()
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "0020")
            document_id = str(uuid4())
            connection.execute(
                text("""INSERT INTO t_rag_document
                (document_id,tenant_id,owner,version,filename,content,content_sha256,index_digest,parser_version,
                 active,subjects,groups,roles,request_id,request_digest,created_at)
                VALUES (:id,'synthetic','human:alice','1','legacy.txt','unchanged synthetic source',:hash,:hash,
                'synthetic-txt-char512-overlap64-v1',1,'["human:alice"]','[]','[]',:request,:hash,'2026-11-06 00:00:00')"""),
                {"id": document_id, "hash": "a" * 64, "request": str(uuid4())},
            )
            command.upgrade(config, "head")
            row = connection.execute(
                text(
                    "SELECT content,index_digest,vector_index,vector_digest,neural_index,neural_digest "
                    "FROM t_rag_document WHERE document_id=:id"
                ),
                {"id": document_id},
            ).one()
            assert tuple(row) == ("unchanged synthetic source", "a" * 64, None, None, None, None)
            # 升级到 head 后库版本必须等于当前迁移头（历史字面量"0022"随迁移演进腐化，改为动态断言；父2026-11-12）
            from alembic.script import ScriptDirectory

            assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
                ScriptDirectory.from_config(config).get_current_head()
            )
    finally:
        engine.dispose()
