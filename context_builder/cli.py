import json
import sys
from .builder import ContextBuilder


def main():
    query = " ".join(sys.argv[1:]) or "ноутбук до 60 тысяч для учёбы"
    result = ContextBuilder().build(query)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()