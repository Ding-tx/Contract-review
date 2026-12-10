# 法规库种子数据

- 来源：国家法律法规数据库（flk.npc.gov.cn）等公开渠道的公开文本，人工下载后整理为 `laws/<law_id>.md`：首行 `# 法规全称`，元数据写在 YAML frontmatter（law_id、level、issuer、promulgated_date、effective_date、validity）。
- 首批范围（CR-13）：《民法典》合同编及总则编相关章节、《最高人民法院关于适用〈中华人民共和国民法典〉合同编通则若干问题的解释》、担保制度解释、买卖合同解释、《劳动合同法》、已废止的《合同法》（validity=已废止，供 check_validity 使用）。
- 导入：`make seed S=law-kb` → 按"条"切分、生成 tsv 与 embedding；按 `law_id + article_no` upsert，幂等。
- AI 无法联网下载时：CR-13 标 `[!]`，由人放入文件后继续；在此之前用 `laws/_fixture_civil_code_excerpt.md`（CR-13 创建，包含第 496、497、585、588、692、705 条）完成开发与单测。
