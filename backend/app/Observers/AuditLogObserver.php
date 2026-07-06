<?php

namespace App\Observers;

use App\Models\AdminAuditLog;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Str;

/**
 * Generic observer attached (in AppServiceProvider::boot()) to every model an
 * admin can write to, so "every write action from an admin endpoint creates
 * an audit log" holds without repeating logging code in each controller.
 *
 * It only writes a log row when the request is authenticated on the "admin"
 * guard -- this is also what keeps it from mislogging changes made by
 * subscribers themselves or by automated jobs/webhooks (trial expiry,
 * payment webhooks, etc.) as if an admin made them, since those run without
 * an authenticated admin guard.
 */
class AuditLogObserver
{
    public function created(Model $model): void
    {
        $this->log('created', $model, null, $model->getAttributes());
    }

    public function updated(Model $model): void
    {
        $before = array_intersect_key($model->getOriginal(), $model->getChanges());
        $this->log('updated', $model, $before, $model->getChanges());
    }

    public function deleted(Model $model): void
    {
        $this->log('deleted', $model, $model->getAttributes(), null);
    }

    private function log(string $event, Model $model, ?array $before, ?array $after): void
    {
        if (! Auth::guard('admin')->check()) {
            return;
        }

        AdminAuditLog::query()->create([
            'admin_user_id' => Auth::guard('admin')->id(),
            'action' => Str::snake(class_basename($model)).'.'.$event,
            'target_type' => class_basename($model),
            'target_id' => $model->getKey(),
            'changes' => ['before' => $before, 'after' => $after],
        ]);
    }
}
