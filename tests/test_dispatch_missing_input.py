"""缺输入不能算成功：paperreview 分支没找到 PDF 时必须返回非 ok 状态。

否则 composite 执行会把「未找到 PDF 路径…」这条指导语当作子任务的 ok 结果，
下游继续跑并把它当上游证据（fail-open）。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dispatcher import dispatch_single


def test_missing_pdf_is_not_success():
    rec = dispatch_single("审这篇论文 /nope/missing.pdf", "paperreview-agent", 5)
    assert rec["status"] == "needs-input"
    assert "未找到 PDF" in rec["answer"]
