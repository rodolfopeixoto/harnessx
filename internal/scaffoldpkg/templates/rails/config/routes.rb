# frozen_string_literal: true

Rails.application.routes.draw do
  get '/healthz', to: 'health#index'
end
