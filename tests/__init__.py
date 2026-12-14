# -*- coding: utf-8 -*-
"""测试包。全部离线，不依赖微信、不联网。

**这个包里有什么**
  test_engine.py       引擎骨架：角色分流、权限、指令、归档、免打扰
  test_intelligent.py  智能层：记忆两层与淘汰、决策四种结果、拟人化、AgentBrain
  test_webui.py        网页接口：真起 HTTP 服务，打 25 个 /api 接口，含 owners 与来源校验
  合计 47 个用例。

**为什么这里几乎没代码**
只有这一行 docstring 和编码声明——它的作用是让 `tests` 成为一个**包**，
这样 `python -m unittest discover -s tests` 才能按包导入、各用例间共享同一套
相对导入环境。没有它，某些调用方式下会出现导入路径不一致。

**跑法**（在项目根目录）
    .venv\\Scripts\\python.exe -m unittest discover -s tests
    .venv\\Scripts\\python.exe -m unittest tests.test_webui -v      # 只跑一个文件

**设计原则**
所有用例都用 MockGateway + FakeLLM + 临时目录，所以能在没有微信、没有网络的
机器上跑，也适合放进 CI。真实收发由 scripts/live_smoke.py 单独验证。
"""
