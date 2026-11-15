# eval：跑测试套件。这是本仓唯一需要「记住」的命令，其余用法见 README。
.PHONY: eval

eval:
	python3 -m pytest tests -q
