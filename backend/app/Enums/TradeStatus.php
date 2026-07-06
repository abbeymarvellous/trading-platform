<?php

namespace App\Enums;

enum TradeStatus: string
{
    case Open = 'open';
    case ClosedTp = 'closed_tp';
    case ClosedSl = 'closed_sl';
    case Cancelled = 'cancelled';
}
