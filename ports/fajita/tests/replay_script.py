"""Read the shared Home/key prelude and the selected fixed replay in order."""


def script(root, name):
    common = (root/'ui_check.h').read_text().split('static const struct test_step steps[] = {', 1)[1]
    return common.split('#ifdef POWER_CHECK', 1)[0] + (root/name).read_text()
