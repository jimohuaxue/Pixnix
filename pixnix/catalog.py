"""Read a compatible endpoint's catalog without changing its active settings."""

from urllib.parse import quote

import httpx

from .preferences import network

WINDOW = (
    "context_length",
    "context_window",
    "context_size",
    "max_context_length",
    "max_model_len",
    "max_position_embeddings",
    "max_sequence_length",
    "max_seq_len",
    "n_ctx",
    "ctx_size",
    "max_input_tokens",
)
OUTPUT = ("max_output_tokens", "max_completion_tokens", "max_new_tokens")


def model_client(base):
    return httpx.Client(timeout=9, follow_redirects=False, **network(base))


def metadata(model):
    sources = [model] + [
        model[k]
        for k in (
            "top_provider",
            "config",
            "metadata",
            "capabilities",
            "limits",
            "model_info",
        )
        if isinstance(model.get(k), dict)
    ]

    def size(fields):
        for key in fields:
            for source in sources:
                value = source.get(key)
                if (
                    isinstance(value, str)
                    and value.replace(",", "").isascii()
                    and value.replace(",", "").isdigit()
                    and len(value) < 15
                ):
                    value = int(value.replace(",", ""))
                if type(value) in (int, float) and 0 < value <= 1_000_000_000:
                    return int(value)
        return None

    modalities = model.get("modalities", {})
    inputs = modalities.get("input", []) if isinstance(modalities, dict) else modalities
    flags = [
        name
        for name, field in [("推理", "reasoning"), ("工具", "tool_call")]
        if model.get(field) is True
    ]
    if isinstance(inputs, list):
        flags += [
            name
            for name, key in [("图片", "image"), ("音频", "audio"), ("PDF", "pdf")]
            if key in inputs
        ]
    return {
        "id": model.get("id") or model.get("name"),
        "context": size(WINDOW),
        "input": size(("max_input_tokens",)),
        "output": size(OUTPUT),
        "features": flags,
    }


def fetch(client, base, key, suffix="", params=None):
    headers = {"Authorization": "Bearer " + key} if key else {}
    try:
        response = client.get(base + "/models" + suffix, headers=headers, params=params)
        if response.status_code in (401, 403):
            raise PermissionError("端点拒绝访问，请检查 API Key 和模型权限。")
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        raise ValueError(f"模型目录返回 HTTP {exc.response.status_code}") from None
    except (httpx.HTTPError, ValueError, UnicodeError):
        raise ValueError(
            "模型目录不可用，请检查端点地址，或手动填写模型 ID。"
        ) from None


def catalog(base, key, candidates, model=None):
    with model_client(base) as client:
        try:
            if model:
                if model in (".", ".."):
                    raise ValueError("模型 ID 无效")
                row = fetch(client, base, key, "/" + quote(model, safe=""))
                if isinstance(row, dict) and isinstance(row.get("data"), dict):
                    row = row["data"]
                if not isinstance(row, dict) or row.get("id", model) != model:
                    raise ValueError("没有此模型的参数")
                return metadata({**row, "id": model})
            error = "没有可用的模型目录"
            for candidate in candidates:
                try:
                    payload = fetch(client, candidate, key)
                    rows = entries(payload)
                except ValueError as exc:
                    error = str(exc)
                    continue
                models, cursors = {}, set()
                while True:
                    for row in rows:
                        if isinstance(row, str):
                            row = {"id": row}
                        if not isinstance(row, dict):
                            continue
                        item = metadata(row)
                        name = item["id"]
                        if isinstance(name, str) and name.strip():
                            models.setdefault(name, item)
                    if not isinstance(payload, dict) or not payload.get("has_more"):
                        break
                    cursor = payload.get("last_id") or payload.get("next_cursor")
                    if (
                        not isinstance(cursor, str)
                        or cursor in cursors
                        or len(cursors) >= 100
                    ):
                        raise ValueError("目录分页异常，未取得完整模型列表。")
                    cursors.add(cursor)
                    param = "after" if payload.get("last_id") else "cursor"
                    payload = fetch(client, candidate, key, params={param: cursor})
                    rows = entries(payload)
                return {"base": candidate, "models": list(models.values())}
            raise ValueError(error)
        except PermissionError as exc:
            raise ValueError(str(exc)) from None


def entries(payload):
    rows = (
        payload.get("data", payload.get("models"))
        if isinstance(payload, dict)
        else payload
    )
    if not isinstance(rows, list):
        raise ValueError("端点未返回有效的模型列表。")  # noqa: TRY004 - upstream data validation
    return rows
