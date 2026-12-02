# 这个模块统一封装接口动作和阶段动作的重试规则。
# 主流程只关心阶段顺序和成功条件，不再重复维护重试次数、日志输出和等待逻辑。
from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import TypeVar

from support.logging_utils import RunLogger


ResultType = TypeVar("ResultType")


class RetryManager:
    # 这个对象负责执行带重试的动作，并在每次尝试期间记录阶段日志。
    #
    # 重试预算分成两部分：
    #   - attempt_limit：普通失败（网络抖动、业务码异常）的尝试次数，间隔固定为 interval_seconds；
    #   - rate_limit_attempts：HTTP 429/503 限流时的额外尝试次数，等待时间按
    #     Retry-After 或指数退避计算。服务端限流是按出口 IP 计时的，
    #     固定 5 秒连打三次只会继续吃 429，所以这里单独给足等待预算。
    def __init__(
        self,
        attempt_limit: int,
        interval_seconds: int,
        logger: RunLogger,
        rate_limit_attempts: int = 0,
        max_interval_seconds: int = 300,
        jitter_ratio: float = 0.2,
    ) -> None:
        self.attempt_limit = attempt_limit
        self.interval_seconds = interval_seconds
        self.logger = logger
        self.rate_limit_attempts = max(0, rate_limit_attempts)
        self.max_interval_seconds = max(1, max_interval_seconds)
        self.jitter_ratio = max(0.0, jitter_ratio)

    @property
    def total_attempt_limit(self) -> int:
        # 限流重试预算叠加在普通重试预算之上，日志里展示的也是这个总数。
        return self.attempt_limit + self.rate_limit_attempts

    def execute(
        self,
        stage: str,
        action: Callable[[int], ResultType],
        should_retry: Callable[[ResultType], tuple[bool, str]],
        is_rate_limited: Callable[[ResultType], bool] | None = None,
    ) -> ResultType:
        # should_retry 返回两个值，第一个值表示是否继续重试，第二个值表示这次失败的具体原因。
        # is_rate_limited 用于识别限流响应，命中后走更长的退避等待。
        last_result: ResultType | None = None
        budget = self.total_attempt_limit
        for attempt in range(1, budget + 1):
            # 每次尝试开始前先写日志，便于在控制台和 Summary 中还原执行顺序。
            self.logger.info(stage, f"开始第 {attempt} 次执行")
            result = action(attempt)
            last_result = result
            retry_needed, reason = should_retry(result)
            if not retry_needed:
                # 首次失败后如果重试成功，会额外记录成功发生在第几次尝试。
                if attempt > 1:
                    self.logger.success(stage, f"第 {attempt} 次执行成功")
                return result

            if attempt == budget:
                # 达到最后一次尝试后不再等待，直接把最后一次结果交给调用方处理。
                self.logger.error(
                    stage,
                    f"已达到最大执行次数 {budget} 次，最后失败原因: {reason}",
                )
                return result

            # 仍有剩余次数时，先计算等待时间，再记录失败原因并等待。
            limited = bool(is_rate_limited and is_rate_limited(result))
            delay_seconds = self._delay_seconds(attempt, result, limited)
            self.logger.error(
                stage,
                (
                    f"第 {attempt} 次执行失败，"
                    f"{int(round(delay_seconds))} 秒后重试。"
                    f"失败原因: {reason}"
                ),
            )
            time.sleep(delay_seconds)

        return last_result  # type: ignore[return-value]

    def _delay_seconds(
        self, attempt: int, result: ResultType, limited: bool
    ) -> float:
        # 等待时间优先级：服务端 Retry-After > 限流指数退避 > 普通固定间隔。
        retry_after = getattr(result, "retry_after_seconds", None)
        if retry_after is not None:
            base = float(retry_after)
        elif limited:
            # 限流场景至少从 10 秒起步，之后每次翻倍（10/20/40/80...）。
            base = max(float(self.interval_seconds), 10.0) * (2 ** (attempt - 1))
        else:
            base = float(self.interval_seconds)

        # 上限避免服务端给出异常大的 Retry-After 把整个任务挂死。
        base = min(base, float(self.max_interval_seconds))
        if self.jitter_ratio <= 0 or base <= 0:
            return base
        # 加入抖动，避免同一出口上的多个实例在同一秒内再次撞上限流。
        spread = base * self.jitter_ratio
        return max(0.0, base + random.uniform(-spread, spread))
