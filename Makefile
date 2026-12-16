.PHONY: test evidence registry clean

test:
	python -m unittest discover -s tests -t . -v

registry:
	python -m src.tools.cli registry

evidence:
	python scripts/stage4_1a_report.py

clean:
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
