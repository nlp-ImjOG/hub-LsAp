#!/usr/bin/env python3
"""购物助手服务入口。"""
import argparse
from pathlib import Path

import uvicorn

from router.app import create_app


def main():
    parser = argparse.ArgumentParser(description="JEV + DeepSeek 购物助手")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8780)
    parser.add_argument("--static-dir", default=str(Path(__file__).with_name("static")))
    args = parser.parse_args()
    app = create_app(static_dir=args.static_dir)
    print(f"Serving at http://{args.host}:{args.port}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
