"""兼容旧文档构建入口，只维护唯一首期方案。"""
from pathlib import Path
import runpy

runpy.run_path(str(Path(__file__).resolve().parent.parent / 'qt-unified-send/build_review.py'), run_name='__main__')
