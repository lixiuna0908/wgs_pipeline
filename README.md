# WGS/WES 基因测序自动化分析流水线 (WGS Pipeline)

本项目是一个端到端的全基因组 (WGS) 和外显子组 (WES) 测序数据自动化分析与解读流水线。系统能够自动监听用户上传的 FastQ 数据，执行底层的生物信息学分析，并调用大语言模型 (LLM) 生成结构化的多维度基因检测报告，最后推送至 Redis 队列供下游业务系统消费。

## 核心架构与工作流

整个系统实现了“黑盒”式的自动化运转，核心流程如下：

1.  **数据监听与调度 (`wgs_queue_manager.py`)**：
    *   后台常驻进程（推荐使用 PM2 守护）。
    *   监听特定目录下的 FastQ 文件上传。
    *   发现新样本后，自动触发下游的生信分析流水线。
2.  **生信分析核心 (`wgs_pipeline.py`)**：
    *   执行基础的生物信息学分析，包括比对、变异呼叫 (Variant Calling)、注释等。
    *   包含祖源分析 (ADMIXTURE) 模块，支持计算 26 个全球亚群的成分比例，并能自动处理低深度测序高缺失率下的兜底逻辑。
    *   输出包含变异信息、祖源成分和样本元数据的中间 JSON 报告。
3.  **大模型智能解读 (`llm_interpreter.py`)**：
    *   接收 `wgs_pipeline.py` 输出的中间 JSON 数据。
    *   调用远端大语言模型 (如 DeepSeek-v3.2)，根据预定义的 17 个专业 JSON 模板（涵盖健康风险、药物指南、遗传倾向、祖源分析等）进行智能映射和文本解读。
    *   **核心特性**：
        *   支持高达 32K Tokens 的长文本输出，确保大型报告（如《药物指南》）不被截断。
        *   内置**跨模块联想推断**逻辑：可根据疾病基因推断暴露风险、饮食偏好等。
        *   内置**严格留空**逻辑：未检测到相关基因且无法推断时，强制留空，不编造数据。
        *   精准的祖源百分比映射与单倍群处理逻辑。
4.  **结果推送**：
    *   大模型解读成功并生成最终的 17 个 JSON 报告后，`wgs_queue_manager.py` 会将报告的存储路径推送至 Redis 队列 (`task_queue`)，供前端或后端业务系统消费展示。

## 核心文件说明

*   `wgs_queue_manager.py`: 自动化队列管理器，负责监听、调度和 Redis 推送。
*   `wgs_pipeline.py`: 生物信息学分析主程序。
*   `llm_interpreter.py`: 大模型智能解读核心脚本。
*   `config.toml`: 配置文件，包含 LLM 的 API Key、Base URL 和模型名称等敏感配置。
*   `biodatahub.py` / `llm_client.py`: 辅助工具或 API 客户端封装。
*   `WGS_PROJECT_PROGRESS.md`: 项目开发进度与修复日志记录。
*   `ERRORS.md`: 常见错误及排查指南。

## 环境依赖

*   Python 3.10+ (推荐使用 Miniconda 环境，如 `wgs_pipeline` env)
*   Redis 服务
*   所需的 Python 包：`openai`, `tomli`, `redis` 等 (可通过 `pip install -r requirements.txt` 安装，若有)。
*   底层的生信软件依赖 (如 bwa, samtools, gatk, admixture 等，需在系统或 conda 环境中配置好)。

## 运行方式

**启动自动化监听服务 (推荐)**：

```bash
# 激活环境
conda activate wgs_pipeline
# 使用 pm2 后台守护运行
pm2 start wgs_queue_manager.py --name "wgs-manager"
pm2 save
```

**手动触发大模型解读 (用于测试或重跑)**：

```bash
conda activate wgs_pipeline
python3 llm_interpreter.py -u <用户ID>
# 例如：python3 llm_interpreter.py -u 10086
```

## 注意事项

*   **API 限制**：`llm_interpreter.py` 高度依赖外部大模型 API。请确保 `config.toml` 中的 API Key 有效且余额充足。
*   **资源监控**：流水线运行会消耗较多 CPU 和内存资源，并发执行时需注意服务器负载。
*   **空值处理**：由于引入了严格的留空逻辑，最终生成的 JSON 报告中，某些项的 `level` 和 `analysis` 字段可能为空字符串 (`""`) 或 `null`，下游解析展示时需做好空值兼容。# wgs_pipeline
