import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { InfoPage } from './InfoPage';

describe('InfoPage', () => {
  it('explains data handling and links to privacy documents', () => {
    render(<InfoPage />);
    expect(screen.getByRole('heading', { name: 'О данных' })).toBeInTheDocument();
    expect(screen.getByText(/AES-256-GCM/)).toBeInTheDocument();
    expect(screen.getByText(/30 дней/)).toBeInTheDocument();
    expect(screen.getAllByText(/«Мои данные»/).length).toBeGreaterThan(0);
    expect(screen.getByRole('link', { name: /Политика конфиденциальности/ })).toHaveAttribute('href', 'https://nyaaa.moe/privacy');
    expect(screen.getByRole('link', { name: /Условия использования/ })).toHaveAttribute('href', 'https://nyaaa.moe/terms');
  });
});
