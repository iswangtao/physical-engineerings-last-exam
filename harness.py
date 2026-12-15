"""Entry point alias for the ple-build-agent harness.

The implementation lives in serve.py (agent loop) and taskbridge.py (PLE task
protocol). This module lets evaluators launch the same harness as `harness.py`.
"""
import serve
import taskbridge

if __name__ == "__main__":
  taskbridge.run(serve.solve)