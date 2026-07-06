<?php

namespace App\Enums;

enum NotificationType: string
{
    case AdminAnnouncement = 'admin_announcement';
    case MajorStrategyChange = 'major_strategy_change';
    case AccountSuspended = 'account_suspended';
    case TrialEndingSoon = 'trial_ending_soon';
    case PaymentFailed = 'payment_failed';
}
