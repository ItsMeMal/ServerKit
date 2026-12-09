export const EMPTY_USER_FORM = Object.freeze({
    email: '',
    username: '',
    password: '',
    confirmPassword: '',
    role: 'developer',
    is_active: true,
    disk_quota_mb: 2048,
    inode_quota: 100000,
    max_websites: 1,
    max_databases: 2,
    max_database_users: 2,
});

export function valuesForUser(user) {
    if (!user) return { ...EMPTY_USER_FORM };

    return {
        ...EMPTY_USER_FORM,
        email: user.email || '',
        username: user.username || '',
        role: user.role || 'developer',
        is_active: user.is_active !== false,
        disk_quota_mb: user.hosting_account?.limits?.disk_quota_mb ?? EMPTY_USER_FORM.disk_quota_mb,
        inode_quota: user.hosting_account?.limits?.inode_quota ?? EMPTY_USER_FORM.inode_quota,
        max_websites: user.hosting_account?.limits?.max_websites ?? EMPTY_USER_FORM.max_websites,
        max_databases: user.hosting_account?.limits?.max_databases ?? EMPTY_USER_FORM.max_databases,
        max_database_users: user.hosting_account?.limits?.max_database_users ?? EMPTY_USER_FORM.max_database_users,
    };
}

export function validateUser(values, { isEditing = false } = {}) {
    const errors = {};
    if (!values.email?.trim()) errors.email = 'Email is required';
    if (!values.username?.trim()) errors.username = 'Username is required';
    if (!isEditing && !values.password) errors.password = 'Password is required for new users';
    if (values.password && values.password.length < 8) {
        errors.password = 'Password must be at least 8 characters';
    }
    if (values.password && values.password !== values.confirmPassword) {
        errors.confirmPassword = 'Passwords do not match';
    }
    if (values.role === 'customer') {
        if (!/^[a-z][a-z0-9_]{2,31}$/.test(values.username?.trim() || '')) {
            errors.username = 'Hosting usernames must be 3–32 lowercase letters, numbers, or underscores, starting with a letter';
        }
        for (const field of ['disk_quota_mb', 'inode_quota', 'max_websites', 'max_databases', 'max_database_users']) {
            const value = Number(values[field]);
            if (!Number.isInteger(value) || value < 0) {
                errors[field] = 'Enter a non-negative whole number (0 = unlimited)';
            }
        }
    }
    return errors;
}

export function userPayload(values, { permissions, includePermissions = false } = {}) {
    const payload = {
        email: values.email.trim(),
        username: values.username.trim(),
        role: values.role,
        is_active: values.is_active,
    };
    if (values.password) payload.password = values.password;
    if (values.role === 'customer') {
        payload.hosting_limits = {
            disk_quota_mb: Number(values.disk_quota_mb),
            inode_quota: Number(values.inode_quota),
            max_websites: Number(values.max_websites),
            max_databases: Number(values.max_databases),
            max_database_users: Number(values.max_database_users),
        };
    }
    if (includePermissions && values.role !== 'admin' && values.role !== 'customer') {
        payload.permissions = permissions;
    }
    return payload;
}
