<?php

namespace App\Jobs;

use App\Mail\GenericMail;
use App\Models\Subscriber;
use App\Services\ResendKeyConfigurator;
use Illuminate\Contracts\Queue\ShouldQueue;
use Illuminate\Foundation\Bus\Dispatchable;
use Illuminate\Queue\InteractsWithQueue;
use Illuminate\Queue\SerializesModels;
use Illuminate\Support\Facades\Mail;

/**
 * Shared queued-email job for every subscriber-facing transactional email
 * (trial ending, payment failed/confirmed, announcements, support ticket
 * replies) -- see GenericMail for why one parameterized mailable is used
 * instead of one class per email type.
 */
class SendSubscriberMail implements ShouldQueue
{
    use Dispatchable, InteractsWithQueue, SerializesModels;

    /**
     * @param  array<int, string>  $lines
     */
    public function __construct(
        public int $subscriberId,
        public string $subjectLine,
        public string $heading,
        public array $lines,
    ) {}

    public function handle(ResendKeyConfigurator $resendKeyConfigurator): void
    {
        $resendKeyConfigurator->sync();

        $subscriber = Subscriber::query()->find($this->subscriberId);

        if (! $subscriber) {
            return;
        }

        Mail::to($subscriber->email)->queue(new GenericMail(
            subjectLine: $this->subjectLine,
            heading: $this->heading,
            lines: $this->lines,
        ));
    }
}
