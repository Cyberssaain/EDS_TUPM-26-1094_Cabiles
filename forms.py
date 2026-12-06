from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField, SelectField
from wtforms.validators import InputRequired, Email, Length, EqualTo


class RegisterForm(FlaskForm):
    email = StringField(
        'Email',
        validators=[InputRequired(message='Email is required.'), Email(message='Enter a valid email address.'), Length(max=150)]
    )
    password = PasswordField(
        'Password',
        validators=[InputRequired(message='Password is required.'), Length(min=6, message='Password must be at least 6 characters.')]
    )
    confirm_password = PasswordField(
        'Confirm Password',
        validators=[InputRequired(message='Please confirm your password.'), EqualTo('password', message='Passwords must match.')]
    )
    role = SelectField(
        'Role',
        choices=[('viewer', 'Viewer (Read-Only)'), ('admin', 'Admin (Manage & Refresh)')],
        default='viewer'
    )
    submit = SubmitField('Create Account')


class LoginForm(FlaskForm):
    email = StringField(
        'Email',
        validators=[InputRequired(message='Email is required.'), Email(message='Enter a valid email address.')]
    )
    password = PasswordField(
        'Password',
        validators=[InputRequired(message='Password is required.')]
    )
    submit = SubmitField('Sign In')


class RunPipelineForm(FlaskForm):
    submit = SubmitField('Run / Refresh Analysis')