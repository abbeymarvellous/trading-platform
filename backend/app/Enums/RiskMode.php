<?php

namespace App\Enums;

enum RiskMode: string
{
    case FixedLot = 'fixed_lot';
    case Percentage = 'percentage';
}
