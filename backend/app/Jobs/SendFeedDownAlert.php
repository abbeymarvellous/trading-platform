<?php

namespace App\Jobs;

use App\Mail\GenericMail;
use App\Models\AdminUser;
use App\Services\ResendKeyConfigurator;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Bus\Dispatchable;
use Illuminate\Queue\InteractsWithQueue;
use Illuminate\Queue\SerializesModels;
use Illuminate\Support\Facades\Mail;

class SendFeedDownAlert implements ShouldQueue
{
    use Dispatchable, InteractsWithQueue, SerializesModels;

    public function __construct(public string $feed) {}

    public function handle(ResendKeyConfigurator $resendKeyConfigurator): void
    {
        $resendKeyConfigurator->sync();

        $mail = new GenericMail(
            subjectLine: "Data feed down: {$this->feed}",
            heading: "The {$this->feed} analyzer feed has not reported in",
            lines: [
                "No health-check ping was received from the \"{$this->feed}\" analyzer process within the configured window.",
                'Signals for this feed will not be generated until it recovers -- check the analyzer process for that broker.',
            ],
        );

        foreach (AdminUser::query()->pluck('email') as $email) {
            Mail::to($email)->queue($mail);
        }
    }
}
