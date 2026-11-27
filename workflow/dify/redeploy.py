"""在 Dify api 容器内执行：重新导入 life_desk_news DSL，发布，并修正 app.workflow_id。

用法：
  docker cp life_desk_news.yml docker-api-1:/tmp/life_desk_news.yml
  docker cp redeploy.py docker-api-1:/tmp/redeploy.py
  docker exec docker-api-1 sh -c 'cd /app/api && PYTHONPATH=/app/api python /tmp/redeploy.py'
"""
import os

from app import app

# 从环境变量读取，避免把个人邮箱 / 租户 ID 硬编码进公开仓库
TENANT_ID = os.environ.get("DIFY_TENANT_ID", "")
APP_ID = os.environ.get("DIFY_APP_ID", "")
EMAIL = os.environ.get("DIFY_ADMIN_EMAIL", "")


def main():
    with app.app_context():
        from extensions.ext_database import db
        from models.account import Account, Tenant, TenantAccountJoin
        from models.model import App
        from models.workflow import Workflow
        from services.app_dsl_service import AppDslService, ImportMode
        from services.workflow_service import WorkflowService
        from sqlalchemy.orm import Session

        acct = db.session.query(Account).filter_by(email=EMAIL).first()
        join = db.session.query(TenantAccountJoin).filter_by(account_id=acct.id).first()
        acct.current_tenant = db.session.query(Tenant).filter_by(id=join.tenant_id).first()
        app_model = db.session.query(App).filter_by(id=APP_ID).first()

        content = open("/tmp/life_desk_news.yml", encoding="utf-8").read()
        result = AppDslService(db.session).import_app(
            account=acct,
            import_mode=ImportMode.YAML_CONTENT,
            yaml_content=content,
            app_id=APP_ID,
        )
        print("IMPORT", result.status, result.error, flush=True)
        db.session.commit()

        # 发布草稿（全部在新 session 内查询，避免跨 session attach）
        with Session(db.engine) as session:
            am = session.query(App).filter_by(id=APP_ID).first()
            acct2 = session.query(Account).filter_by(email=EMAIL).first()
            draft = session.query(Workflow).filter_by(
                app_id=APP_ID, version=Workflow.VERSION_DRAFT
            ).first()
            if not draft:
                print("NO_DRAFT", flush=True)
                return
            published = WorkflowService().publish_workflow(
                session=session,
                app_model=am,
                account=acct2,
                marked_name="v2",
                marked_comment="add llm context",
            )
            session.commit()
            print("PUBLISHED", published.id, flush=True)

            am.workflow_id = published.id
            session.commit()
            print("APP_WORKFLOW_ID_SET", published.id, flush=True)


if __name__ == "__main__":
    main()
