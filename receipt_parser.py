import base64
import json
import os
import anthropic

client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

SYSTEM_PROMPT = """Ты помощник флориста. Тебе дают скриншот отгрузки из МойСклад.
Твоя задача — извлечь все позиции из таблицы и вернуть JSON.

Верни ТОЛЬКО JSON, без пояснений, без markdown, без ```json.

Формат:
{
  "doc_number": "01729",
  "doc_date": "05.07.2026",
  "items": [
    {"name": "роза одн Вэлти", "qty": 2, "unit": "шт", "price": 490, "total": 980},
    ...
  ],
  "total": 10710
}

Правила:
- name: точное название как в таблице
- qty: количество (число)
- unit: единица измерения (шт, г, кг и т.д.)
- price: цена за единицу (число без ₽ и пробелов)
- total: сумма по позиции
- total в корне: общая сумма документа (Итого)
- Если поле не читается — пиши null
"""

def parse_receipt_image(image_bytes: bytes, media_type: str = "image/jpeg") -> dict:
    """
    Принимает байты изображения, возвращает распознанные позиции.
    """
    image_b64 = base64.standard_b64encode(image_bytes).decode("utf-8")

    response = client.messages.create(
        model="claude-sonnet-4-6",
        max_tokens=1000,
        system=SYSTEM_PROMPT,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": image_b64,
                        },
                    },
                    {
                        "type": "text",
                        "text": "Распознай позиции из этой отгрузки МойСклад."
                    }
                ],
            }
        ],
    )

    raw = response.content[0].text.strip()
    # Чистим на случай если модель всё же обернула в ```
    raw = raw.replace("```json", "").replace("```", "").strip()

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"error": "Не удалось разобрать ответ", "raw": raw}


def format_receipt_for_bot(parsed: dict) -> str:
    """
    Форматирует распознанные позиции в читаемый текст для Telegram.
    """
    if "error" in parsed:
        return f"❌ Ошибка распознавания: {parsed['error']}"

    lines = []
    doc_num = parsed.get("doc_number", "—")
    doc_date = parsed.get("doc_date", "—")
    lines.append(f"📄 Отгрузка № {doc_num} от {doc_date}\n")

    items = parsed.get("items", [])
    total_cost = 0
    for i, item in enumerate(items, 1):
        name = item.get("name", "—")
        qty = item.get("qty", "?")
        unit = item.get("unit", "шт")
        price = item.get("price", 0) or 0
        item_total = item.get("total", price * qty) or 0
        total_cost += item_total
        lines.append(f"{i}. {name} — {qty} {unit} × {price} ₽ = {item_total} ₽")

    lines.append(f"\n💰 Себестоимость: {parsed.get('total', total_cost)} ₽")
    return "\n".join(lines)


def receipt_to_composition(parsed: dict) -> str:
    """
    Конвертирует позиции отгрузки в строку состава букета.
    """
    if "error" in parsed or not parsed.get("items"):
        return ""
    parts = []
    for item in parsed["items"]:
        name = item.get("name", "")
        qty = item.get("qty", "")
        unit = item.get("unit", "шт")
        if name:
            parts.append(f"{name} — {qty} {unit}")
    return "\n".join(parts)


def receipt_to_cost(parsed: dict) -> int:
    """
    Возвращает общую себестоимость из документа.
    """
    total = parsed.get("total")
    if total:
        return int(total)
    items = parsed.get("items", [])
    return sum(int(item.get("total", 0) or 0) for item in items)
