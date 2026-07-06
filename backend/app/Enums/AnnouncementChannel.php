<?php

namespace App\Enums;

enum AnnouncementChannel: string
{
    case Dashboard = 'dashboard';
    case Email = 'email';
    case Both = 'both';
}
