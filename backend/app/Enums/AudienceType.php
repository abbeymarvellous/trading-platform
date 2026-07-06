<?php

namespace App\Enums;

enum AudienceType: string
{
    case All = 'all';
    case LicenseStatus = 'license_status';
    case ManualList = 'manual_list';
}
