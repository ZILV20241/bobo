# 知识库结构与维护规则

知识库分为两层：

1. `kb/l0_general.jsonl`、`kb/l1_*.jsonl`、`kb/l2_*.jsonl` 是可用于检索的知识条目。
2. `kb/sources/*.jsonl` 是从 Word、Excel 或飞书页面整理出的来源片段，只用于追溯和人工整理，不直接参与自动回复。

## 知识条目字段

```json
{
  "id": "l2-egg-001",
  "scope": "l2",
  "intent": "gacha",
  "q": "超能下蛋鸭 扭蛋保底",
  "keywords": ["扭蛋", "保底", "抽卡"],
  "a": "对外标准答案",
  "status": "pending",
  "visibility": "public",
  "source": {
    "type": "feishu",
    "name": "超能下蛋鸭产品知识库",
    "locator": "3.1 扭蛋规则"
  },
  "source_id": "src-egg-duck-feishu-001",
  "updated_at": "2026-12-10T12:00:00+08:00",
  "version": 1
}
```

`status` 取值：

- `confirmed`：已经核对，可以作为回答依据。
- `pending`：方向和来源可用，但具体数值或规则待确认。只能生成建议，不能自动发送。
- `draft`：自动抽取或资料整理产生，尚未审核。
- `archived`：保留历史，不参与检索。

`visibility` 取值：

- `public`：允许对玩家展示。
- `internal`：仅内部查看，不进入对外检索和自动回复。

自动回复必须同时满足 `status=confirmed` 且 `visibility=public`。

`pending/public` 可以进入副驾检索，但只会生成建议，不会自动发送；`internal` 无论状态如何都不会进入对外自动回复。

## 来源片段字段

来源片段保存原始资料的可检索文本、来源文件或飞书页面位置、所属路径和未提取的图片数量。它们默认是 `draft/internal`。

飞书内容进入系统时，应记录文档名称、页面或章节标题、查看日期和原始链接；无法从只读页面识别的嵌入表格或图片要明确标记为未提取。

## 导入方式

界面可手工新增知识，并通过“状态”和“可见性”控制是否允许对外。

Word 和 Excel 批量导入：

```bash
python tools/import_boke_materials.py --project egg_duck --docx "产品知识库.docx"
python tools/import_boke_materials.py --xlsx "质检标准.xlsx"
```

产品资料只会生成来源片段。将片段整理成问答并核对后，才提升为 `confirmed/public` 知识条目。

飞书页面查看后整理出的 JSON 片段可用标准库工具导入：

```bash
python tools/import_source_json.py \
  --project egg_duck \
  --file feishu_sections.json \
  --source-name "超能下蛋鸭飞书知识库" \
  --source-url "飞书页面链接" \
  --replace
```

导入内容同样保持为 `draft/internal`。

飞书 FAQ 表可使用完整问答文件或两列复制结果导入：

```bash
# 单文件：[{"q":"标准问","a":"完整答案"}]
python tools/import_faq_pairs.py \
  --project egg_duck \
  --pairs-file faq_pairs.json \
  --source-name "游戏客服 FAQ 补充校验" \
  --source-url "飞书表格链接" \
  --status pending \
  --visibility internal

# 问题、答案分别从表格列复制时
python tools/import_faq_pairs.py \
  --project speed_rush \
  --questions-file questions.json \
  --answers-file answers.json \
  --answers-order reverse \
  --source-name "游戏客服 FAQ 补充校验" \
  --source-url "飞书表格链接" \
  --status pending \
  --visibility internal
```

飞书文档采集文本可拆成章节来源和问答：

```bash
python tools/import_feishu_doc_capture.py \
  --project speed_rush \
  --text-file speed_rush_faq.txt \
  --source-name "一路狂飙FAQ（全文采集）" \
  --source-url "飞书文档链接" \
  --status pending \
  --visibility internal
```

导入后应执行质量审计：

```bash
python tools/audit_kb_quality.py --project egg_duck
python tools/audit_kb_quality.py --project speed_rush
```

## 数据处理原则

内部来源保留原始内容，包括玩家 ID、订单号、联系方式和后台查询字段，确保售后核查与搜索不受影响。只有在对外展示、发送给外部模型或生成公开答案时，才处理与业务无关的个人信息；业务必需的订单号、玩家 ID、金额和时间不得随意删除。
