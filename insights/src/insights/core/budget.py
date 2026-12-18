from threading import RLock

from insights.core.models import BudgetSnapshot


class BudgetExceeded(RuntimeError):
    pass


class Budget:
    def __init__(self, max_usd, max_tokens, pricing, snapshot=None):
        self.max_usd = max_usd
        self.max_tokens = max_tokens
        self.pricing = pricing
        self.snapshot = snapshot or BudgetSnapshot()
        self.lock = RLock()

    def price(self, model, tokens_in, tokens_out):
        if model not in self.pricing:
            raise ValueError(f"No confirmed pricing configured for {model}")
        rates = self.pricing[model]
        return (tokens_in * rates["input"] + tokens_out * rates.get("output", 0)) / 1000000

    def check(self, model, tokens_in, tokens_out):
        cost = self.price(model, tokens_in, tokens_out)
        used = self.snapshot
        if (
            used.cost_usd + cost > self.max_usd + 1e-12
            or used.tokens_in + used.tokens_out + tokens_in + tokens_out > self.max_tokens
        ):
            used.exhausted = True
            raise BudgetExceeded(
                "Budget cannot cover the next call; returning partial verified results"
            )
        return cost

    def record(self, tokens_in, tokens_out, cost):
        self.snapshot.tokens_in += tokens_in
        self.snapshot.tokens_out += tokens_out
        self.snapshot.cost_usd += cost

    def reserve_external(self, cost):
        if self.snapshot.cost_usd + cost > self.max_usd + 1e-12:
            self.snapshot.exhausted = True
            raise BudgetExceeded("Budget cannot cover the next external query")
