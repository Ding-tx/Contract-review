# 法规库种子数据

- 来源：国家法律法规数据库（flk.npc.gov.cn）等公开渠道的公开文本，人工下载后整理为 `laws/<law_id>.md`：首行 `# 法规全称`，元数据写在 YAML frontmatter（law_id、level、issuer、promulgated_date、effective_date、validity，已废止的加 replaced_by：替代法规全称）。
- 首批范围（CR-13）：《民法典》合同编及总则编相关章节、《最高人民法院关于适用〈中华人民共和国民法典〉合同编通则若干问题的解释》、担保制度解释、买卖合同解释、《劳动合同法》、已废止的《合同法》（validity=已废止，供 check_validity 使用）。
- 导入：`make seed S=law-kb` → 按"条"切分、生成 tsv 与 embedding；按 `law_id + article_no` upsert，幂等。
- AI 无法联网下载时：CR-13 标 `[!]`，由人放入文件后继续；在此之前用 `laws/_fixture_civil_code_excerpt.md`（CR-13 创建，包含第 496、497、585、588、692、705 条）完成开发与单测。

## 当前状态（CR-13）
- 已有开发用摘录：`laws/_fixture_civil_code_excerpt.md`（民法典第 496、497、577、584、585、588、641、686、692、705 条）、`laws/_fixture_contract_law_excerpt.md`（已废止《合同法》第 114 条）。两份摘录用于开发与单测，入库正式数据前须以官方文本逐字核对。
- 待人工放入：上面"首批范围"所列法规的完整文本（按本文件开头的格式整理为 `laws/<law_id>.md`）。放入后执行 `make seed S=law-kb`；完整《民法典》导入后可删除 `_fixture_civil_code_excerpt.md`（两者 law_id 相同，以后导入的为准）。
- 切分规则：Markdown 标题或单独成行的"第X编 / 分编 / 章 / 节"组成 `chapter_path`；行首"第X条""第X条之一"开始一条，`article_no` 为"585""133-1"。
- 向量：`ADP_LLM_ENDPOINTS` 配置了 `embed`（bge-m3，1024 维）时生成；未配置或调用失败时只生成 tsv，下次导入自动补生成。
