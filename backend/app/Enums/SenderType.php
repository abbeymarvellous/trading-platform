<?php

namespace App\Enums;

enum SenderType: string
{
    case Subscriber = 'subscriber';
    case Admin = 'admin';
}
