"""P5-1 测试基础设施自检：验证共享 fixture 可用、标记可选择运行。"""

from __future__ import annotations

import sqlite3

import pytest

from ev_charging.recsys.serving.llm_client import LLMResponse


@pytest.mark.unit
def test_fake_llm_client_is_deterministic_and_offline(fake_llm_client):
    fake_llm_client.set_response("绿电充足，建议 23:00 充电")
    resp = fake_llm_client.chat(user_message="什么时候充电最绿？", temperature=0.3)

    assert isinstance(resp, LLMResponse)
    assert resp.content == "绿电充足，建议 23:00 充电"
    # 调用被记录，可供断言
    assert fake_llm_client.calls[-1]["user_message"] == "什么时候充电最绿？"
    assert fake_llm_client.calls[-1]["temperature"] == 0.3


@pytest.mark.unit
def test_fake_llm_client_queue(fake_llm_client):
    fake_llm_client.queue_responses(
        LLMResponse(content="第一轮"),
        LLMResponse(content="第二轮"),
    )
    assert fake_llm_client.chat().content == "第一轮"
    assert fake_llm_client.chat().content == "第二轮"
    # 队列耗尽后回退默认
    assert fake_llm_client.chat().content == "（测试响应）"


@pytest.mark.unit
def test_tmp_db_path_is_isolated_and_writable(tmp_db_path):
    assert not tmp_db_path.exists()  # 文件尚未创建
    conn = sqlite3.connect(tmp_db_path)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()
    assert tmp_db_path.exists()
