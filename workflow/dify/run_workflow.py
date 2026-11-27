"""在 Dify api 容器内运行：真实执行一次 life_desk_news 工作流并打印结果。

用法：
  docker cp run_workflow.py docker-api-1:/tmp/run_workflow.py
  docker exec docker-api-1 sh -c 'cd /app/api && python /tmp/run_workflow.py'
"""
import json
import os
import time

from app import app

# 从环境变量读取，避免把个人邮箱 / 租户 ID 硬编码进公开仓库
TENANT_ID = os.environ.get("DIFY_TENANT_ID", "")
APP_ID = os.environ.get("DIFY_APP_ID", "")
EMAIL = os.environ.get("DIFY_ADMIN_EMAIL", "")

SAMPLE = json.dumps(
    [
        {
            "title": "DeepSeek 发布新一代推理模型，Agent 工具调用能力提升",
            "url": "https://example.com/news/deepseek-reasoning",
            "source": "示例源A",
            "published_at": "2026-11-27",
        },
        {
            "title": "Dify 1.9 工作流支持结构化输出，RAG 知识库可直接引用",
            "url": "https://example.com/news/dify-19",
            "source": "示例源B",
            "published_at": "2026-11-27",
        },
        {
            "title": "DeepSeek 发布新一代推理模型，Agent 工具调用能力提升",
            "url": "https://example.com/news/deepseek-reasoning",
            "source": "示例源A dup",
            "published_at": "2026-11-27",
        },
    ],
    ensure_ascii=False,
)


def main():
    with app.app_context():
        from extensions.ext_database import db
        from models.account import Account, Tenant, TenantAccountJoin
        from models.model import App, EndUser
        from services.app_generate_service import AppGenerateService
        from services.app_service import AppService
        from libs.infinite_scroll_pagination import InfiniteScrollPagination

        acct = db.session.query(Account).filter_by(email=EMAIL).first()
        join = db.session.query(TenantAccountJoin).filter_by(account_id=acct.id).first()
        acct.current_tenant = db.session.query(Tenant).filter_by(id=join.tenant_id).first()

        app_model = db.session.query(App).filter_by(id=APP_ID).first()

        # 复用或创建 service API 的 end user
        svc = AppService()
        end_user = None
        if hasattr(svc, "get_or_create_end_user"):
            try:
                end_user = svc.get_or_create_end_user(app_model=app_model, external_user_id="bench-runner")
            except TypeError:
                pass
        if end_user is None:
            end_user = EndUser(
                tenant_id=TENANT_ID,
                app_id=APP_ID,
                type="service_api",
                external_user_id="bench-runner",
                name="bench-runner",
                session_id="bench-session-001",
            )
            db.session.add(end_user)
            db.session.commit()

        args = {
            "inputs": {"news_batch": SAMPLE},
            "response_mode": "blocking",
            "user": "bench-runner",
        }
        t0 = time.time()
        print("RUN_START", flush=True)
        try:
            result = AppGenerateService.generate(
                app_model=app_model,
                user=end_user,
                args=args,
                invoke_from="service-api",
                streaming=False,
            )
            print("ELAPSED", round(time.time() - t0, 2), flush=True)
            print("RESULT_TYPE", type(result).__name__, flush=True)
            try:
                print("RESULT", json.dumps(result, ensure_ascii=False, default=str)[:4000], flush=True)
            except Exception:
                print("RESULT_RAW", str(result)[:4000], flush=True)
        except Exception as e:
            print("RUN_ERROR", type(e).__name__, str(e)[:2000], flush=True)


if __name__ == "__main__":
    main()
