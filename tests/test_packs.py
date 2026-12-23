"""按视觉、状态机、持久化与面板的顺序运行开箱测试。"""

import test_pack_counter
import test_pack_icons
import test_pack_panel
import test_pack_storage
import test_pack_vision


def main():
    results = (test_pack_icons.main(), test_pack_vision.main(), test_pack_counter.main(),
               test_pack_storage.main(), test_pack_panel.main())
    return all(results)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
