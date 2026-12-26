class Conflict(ValueError):
    pass


class Duplicate(Conflict):
    def __init__(self, target):
        self.target = target
        super().__init__(
            f"DOI 已登记在 {target['id']}《{target['meta']['title']}》，请先核对两张卡片。"
        )


class Missing(ValueError):
    pass
