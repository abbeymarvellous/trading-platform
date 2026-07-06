<?php

use Illuminate\Foundation\Inspiring;
use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\Schedule;

Artisan::command('inspire', function () {
    $this->comment(Inspiring::quote());
})->purpose('Display an inspiring quote');

Schedule::command('signals:expire-stale')->everyMinute()->withoutOverlapping();
Schedule::command('analyzer:check-feed-health')->everyFiveMinutes()->withoutOverlapping();
Schedule::command('subscribers:expire-and-notify')->daily()->withoutOverlapping();
Schedule::command('subscribers:charge-renewals')->dailyAt('01:00')->withoutOverlapping();
