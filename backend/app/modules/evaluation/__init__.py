"""``evaluation`` 模块：**离线**评估（项目书 7.6 / 16.2 / 13.1）。

不要在这里 import 任何东西：本包的模块导入期必须保持零副作用，可选后端
（pyBKT / py-irt / PyEdmine）只在真正调用时才懒加载。入口一览：

* 契约：``contracts.EvaluationRunner`` / ``EvaluationRequest`` / ``EvaluationReport``
* 数据集：``dataset.load_eval_dataset``（DB 只读 / inline / jsonl / json / csv）
* 指标：``metrics.compute_metrics`` / ``roc_auc`` / ``expected_calibration_error``
* 基线：``baselines.RuleBetaBaseline`` / ``MajorityBaseline``
* 可选后端：``adapters.PyBKTAdapter`` / ``PyIrtAdapter`` / ``PyEdmineAdapter``
* 编排与接口：``runner.OfflineEvaluationRunner`` / ``api.router``
* 命令行：``python -m app.modules.evaluation.cli --help``
"""