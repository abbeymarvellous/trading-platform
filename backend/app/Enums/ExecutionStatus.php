<?php

namespace App\Enums;

enum ExecutionStatus: string
{
    case Pending = 'pending';
    case Placed = 'placed';
    case Filled = 'filled';
    case Expired = 'expired';
    case Rejected = 'rejected';
}
