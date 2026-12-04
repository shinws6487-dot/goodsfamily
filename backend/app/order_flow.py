"""주문 상태 흐름 (상태 기계, state machine).

비유: 택배 조회 화면의 단계. 정해진 다음 단계로만 갈 수 있고, 건너뛰거나 되돌아갈 수 없습니다.

 구매대행(buy):  requested → paid → purchased → at_warehouse → inspected → shipped → customs → delivered
 배송대행(ship): requested → paid → at_warehouse → … (고객이 직접 공식몰에서 사므로 purchased 없음)
 취소·환불:      requested → cancelled (결제 전 취소)
                 paid / purchased → refund_pending → refunded (결제 후 취소, 공식몰 주문 취소 등)
"""
STATUS_LABELS = {
    "requested": "신청", "paid": "결제 완료", "purchased": "현지 구매", "at_warehouse": "창고 도착",
    "inspected": "검수·포장", "shipped": "항공 출발", "customs": "통관", "delivered": "배송 완료",
    "cancelled": "취소", "refund_pending": "환불 진행", "refunded": "환불 완료",
}
MAIN_FLOW = ["requested", "paid", "purchased", "at_warehouse", "inspected", "shipped", "customs", "delivered"]

TRANSITIONS = {
    "requested": {"paid", "cancelled"},
    "paid": {"purchased", "at_warehouse", "refund_pending"},
    "purchased": {"at_warehouse", "refund_pending"},
    "at_warehouse": {"inspected"},
    "inspected": {"shipped"},
    "shipped": {"customs"},
    "customs": {"delivered"},
    "refund_pending": {"refunded"},
    "delivered": set(), "cancelled": set(), "refunded": set(),
}


class TransitionError(ValueError):
    pass


def steps_for(mode):
    """화면에 보여 줄 단계 목록"""
    return [s for s in MAIN_FLOW if not (mode == "ship" and s == "purchased")]


def can_move(order, to_status):
    if to_status not in TRANSITIONS.get(order.status, set()):
        return False
    if order.mode == "buy" and order.status == "paid" and to_status == "at_warehouse":
        return False                     # 구매대행은 '현지 구매'를 건너뛸 수 없음
    if order.mode == "ship" and to_status == "purchased":
        return False                     # 배송대행은 우리가 사지 않음
    return True


def next_statuses(order):
    return [s for s in STATUS_LABELS if can_move(order, s)]


def check_move(order, to_status):
    if to_status not in STATUS_LABELS:
        raise TransitionError(f"모르는 상태: {to_status}")
    if not can_move(order, to_status):
        raise TransitionError(f"'{STATUS_LABELS[order.status]}'에서 '{STATUS_LABELS[to_status]}'(으)로 바꿀 수 없어요")
